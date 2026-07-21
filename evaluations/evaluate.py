"""Reproducible offline evaluation and benchmark harness."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import shutil
import statistics
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.config import Settings
from src.verify_helper import verify_model

ROOT = Path(__file__).resolve().parent.parent
CASES_FILE = Path(__file__).with_name("cases.json")
REPORTS_DIR = Path(__file__).with_name("reports")
REQUIRED_FIELDS = {
    "id",
    "category",
    "prompt",
    "dimensional_parameters",
    "mandatory_constraints",
    "tolerances_mm",
    "expected_status",
    "expected_properties",
    "rationale",
    "visual_only_features",
    "model_source",
}


def load_cases() -> list[dict[str, Any]]:
    cases = json.loads(CASES_FILE.read_text(encoding="utf-8"))
    if len(cases) < 30:
        raise ValueError(
            f"At least 30 evaluation cases are required, found {len(cases)}"
        )
    ids: set[str] = set()
    for case in cases:
        missing = REQUIRED_FIELDS - case.keys()
        if missing:
            raise ValueError(
                f"Case {case.get('id', '<unknown>')} misses {sorted(missing)}"
            )
        if case["id"] in ids:
            raise ValueError(f"Duplicate case id: {case['id']}")
        ids.add(case["id"])
    return cases


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * fraction) - 1)]


def distribution(values: list[float]) -> dict[str, float]:
    return {
        "p50": round(statistics.median(values), 3) if values else 0.0,
        "p95": round(percentile(values, 0.95), 3),
        "mean": round(statistics.fmean(values), 3) if values else 0.0,
    }


def expected_criterion_status(criterion: dict[str, Any], case: dict[str, Any]) -> str:
    actual = case["expected_properties"]
    kind = criterion["kind"]
    if kind == "feature":
        return "INCONCLUSIVE"
    if kind == "bounding_box" and "bounding_box_mm" in actual:
        detected = tuple(actual["bounding_box_mm"])
        expected = tuple(criterion["expected"])
        tolerance = criterion.get("tolerance_mm")
        if tolerance is None:
            tolerance = max(0.1, max(expected) * 0.005)
        if not criterion.get("orientation_sensitive"):
            detected, expected = tuple(sorted(detected)), tuple(sorted(expected))
        return (
            "PASS"
            if all(
                abs(a - e) <= tolerance for a, e in zip(detected, expected, strict=True)
            )
            else "FAIL"
        )
    if kind == "solid_count" and "solids" in actual:
        return "PASS" if actual["solids"] == criterion["expected"] else "FAIL"
    if kind == "validity" and "valid" in actual:
        return "PASS" if actual["valid"] == criterion["expected"] else "FAIL"
    return "INCONCLUSIVE"


async def run_pass(
    cases: list[dict[str, Any]], models_dir: Path, settings: Settings, label: str
) -> list[dict[str, Any]]:
    results = []
    for index, case in enumerate(cases, 1):
        model_path = models_dir / f"{case['id']}.py"
        model_path.write_text(case["model_source"], encoding="utf-8")
        started = time.perf_counter()
        result = await verify_model(str(model_path), case["prompt"], settings=settings)
        wall_ms = (time.perf_counter() - started) * 1000
        dumped = result.model_dump(mode="json")
        dumped["artifacts"] = {
            name: f"<content-addressed-cache>/{Path(path).name}"
            for name, path in dumped["artifacts"].items()
        }
        criterion_checks = []
        for criterion in dumped["criterion_results"]:
            expected = expected_criterion_status(criterion, case)
            criterion_checks.append(
                {
                    "id": criterion["id"],
                    "expected": expected,
                    "actual": criterion["status"],
                    "correct": expected == criterion["status"],
                }
            )
        results.append(
            {
                "id": case["id"],
                "category": case["category"],
                "expected_status": case["expected_status"],
                "actual_status": dumped["status"],
                "correct": case["expected_status"] == dumped["status"],
                "wall_ms": wall_ms,
                "criterion_checks": criterion_checks,
                "verification": dumped,
                "pass": label,
            }
        )
        print(
            f"[{label} {index:02d}/{len(cases)}] {case['id']}: "
            f"{dumped['status']} (expected {case['expected_status']}) {wall_ms:.1f} ms",
            flush=True,
        )
    return results


def summarize(cold: list[dict[str, Any]], warm: list[dict[str, Any]]) -> dict[str, Any]:
    final = warm
    tp = sum(
        item["expected_status"] == "PASS" and item["actual_status"] == "PASS"
        for item in final
    )
    tn = sum(
        item["expected_status"] != "PASS" and item["actual_status"] != "PASS"
        for item in final
    )
    fp = sum(
        item["expected_status"] != "PASS" and item["actual_status"] == "PASS"
        for item in final
    )
    fn = sum(
        item["expected_status"] == "PASS" and item["actual_status"] != "PASS"
        for item in final
    )
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    valid_cases = [item for item in final if item["expected_status"] != "ERROR"]
    compiled = [
        item for item in valid_cases if not item["verification"]["compilation_errors"]
    ]
    geometry_cases = [
        item for item in compiled if item["verification"]["geometry"] is not None
    ]
    valid_solids = [
        item
        for item in geometry_cases
        if item["verification"]["geometry"]["valid"]
        and item["verification"]["geometry"]["solids"] > 0
    ]
    criterion_checks = [check for item in final for check in item["criterion_checks"]]
    resolved_checks = [
        check for check in criterion_checks if check["expected"] != "INCONCLUSIVE"
    ]
    phase_names = [
        "total_ms",
        "compilation_ms",
        "export_ms",
        "geometry_analysis_ms",
        "rendering_ms",
        "api_ms",
    ]
    phase_metrics_warm = {
        name: distribution([item["verification"]["timings"][name] for item in final])
        for name in phase_names
    }
    phase_metrics_cold = {
        name: distribution([item["verification"]["timings"][name] for item in cold])
        for name in phase_names
    }
    exact = sum(item["correct"] for item in final)
    return {
        "case_count": len(final),
        "compile_success_rate": len(compiled) / len(valid_cases)
        if valid_cases
        else 0.0,
        "valid_solid_rate": len(valid_solids) / len(geometry_cases)
        if geometry_cases
        else 0.0,
        "prompt_adherence_score": (
            sum(check["correct"] for check in resolved_checks) / len(resolved_checks)
            if resolved_checks
            else 0.0
        ),
        "criterion_coverage": len(resolved_checks) / len(criterion_checks)
        if criterion_checks
        else 0.0,
        "hard_constraint_pass_rate": 1.0 - fp / (fp + tn) if fp + tn else 1.0,
        "exact_status_accuracy": exact / len(final),
        "accuracy": (tp + tn) / len(final),
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "false_positive_rate": fp / (fp + tn) if fp + tn else 0.0,
        "false_negative_rate": fn / (fn + tp) if fn + tp else 0.0,
        "confusion_matrix": {"tp": tp, "tn": tn, "fp": fp, "fn": fn},
        "latency_cold_ms": distribution([item["wall_ms"] for item in cold]),
        "latency_warm_ms": distribution([item["wall_ms"] for item in warm]),
        "phase_timings_cold_ms": phase_metrics_cold,
        "phase_timings_warm_ms": phase_metrics_warm,
        "image_count": sum(
            item["verification"]["diagnostics"].get("image_count", 0) for item in final
        ),
        "image_bytes": sum(
            item["verification"]["diagnostics"].get("image_bytes", 0) for item in final
        ),
        "input_tokens": sum(
            item["verification"]["diagnostics"].get("input_tokens", 0) for item in final
        ),
        "output_tokens": sum(
            item["verification"]["diagnostics"].get("output_tokens", 0)
            for item in final
        ),
        "estimated_cost_usd": sum(
            item["verification"]["diagnostics"].get("estimated_cost_usd", 0.0)
            for item in final
        ),
        "vision_api_calls": sum(
            item["verification"]["diagnostics"].get("api_calls", 0) for item in final
        ),
        "cache_eligible_cases": len(geometry_cases),
        "cache_hit_rate": sum(
            item["verification"]["cache_used"] for item in geometry_cases
        )
        / len(geometry_cases)
        if geometry_cases
        else 0.0,
    }


def markdown_report(report: dict[str, Any]) -> str:
    m = report["metrics"]
    warm_reduction = report["comparison"]["warm_p50_reduction_percent"]
    return f"""# CadQuery MCP evaluation report

Generated: {report["generated_at"]}
Dataset: {m["case_count"]} cases, deterministic/offline mode

| Metric | Result |
|---|---:|
| Compile success rate | {m["compile_success_rate"]:.1%} |
| Valid solid rate | {m["valid_solid_rate"]:.1%} |
| Prompt adherence (resolved criteria) | {m["prompt_adherence_score"]:.1%} |
| Criterion coverage | {m["criterion_coverage"]:.1%} |
| Exact status accuracy | {m["exact_status_accuracy"]:.1%} |
| Binary accuracy | {m["accuracy"]:.1%} |
| Precision / recall / F1 | {m["precision"]:.3f} / {m["recall"]:.3f} / {m["f1"]:.3f} |
| False-positive / false-negative rate | {m["false_positive_rate"]:.1%} / {m["false_negative_rate"]:.1%} |
| Cold p50 / p95 | {m["latency_cold_ms"]["p50"]:.1f} / {m["latency_cold_ms"]["p95"]:.1f} ms |
| Warm p50 / p95 | {m["latency_warm_ms"]["p50"]:.1f} / {m["latency_warm_ms"]["p95"]:.1f} ms |
| Warm p50 reduction vs cold | {warm_reduction:.1f}% |
| Cache hit rate (warm) | {m["cache_hit_rate"]:.1%} |
| Cold compile / export / analysis p50 | {m["phase_timings_cold_ms"]["compilation_ms"]["p50"]:.1f} / {m["phase_timings_cold_ms"]["export_ms"]["p50"]:.1f} / {m["phase_timings_cold_ms"]["geometry_analysis_ms"]["p50"]:.1f} ms |
| Vision calls / images / cost | {m["vision_api_calls"]} / {m["image_count"]} / ${m["estimated_cost_usd"]:.2f} |

`INCONCLUSIVE` is treated as a negative decision, never as `PASS`. Prompt adherence
is scored criterion-by-criterion for criteria whose ground truth is deterministic;
`criterion_coverage` reports the unresolved share separately.
"""


async def evaluate(report_name: str) -> tuple[dict[str, Any], Path, Path]:
    cases = load_cases()
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    temporary_parent = Path(__file__).with_name(".tmp")
    temporary_parent.mkdir(exist_ok=True)
    temp_root = temporary_parent / f"run-{uuid.uuid4().hex}"
    temp_root.mkdir()
    try:
        models_dir = temp_root / "models"
        models_dir.mkdir()
        cache_dir = temp_root / "cache"
        settings = Settings(
            30, 60, 256, "BLENDER_EEVEE_NEXT", "blender", "o4-mini", "off", cache_dir
        )
        cold = await run_pass(cases, models_dir, settings, "cold")
        warm = await run_pass(cases, models_dir, settings, "warm")
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)
    metrics = summarize(cold, warm)
    cold_p50 = metrics["latency_cold_ms"]["p50"]
    warm_p50 = metrics["latency_warm_ms"]["p50"]
    report = {
        "schema_version": "1.0",
        "generated_at": datetime.now(UTC).isoformat(),
        "dataset": str(CASES_FILE.relative_to(ROOT)),
        "configuration": {"vision_mode": "off", "execution_timeout_seconds": 30},
        "metrics": metrics,
        "comparison": {
            "warm_p50_reduction_percent": (cold_p50 - warm_p50) / cold_p50 * 100
            if cold_p50
            else 0.0
        },
        "cold_results": cold,
        "warm_results": warm,
    }
    json_path = REPORTS_DIR / f"{report_name}.json"
    md_path = REPORTS_DIR / f"{report_name}.md"
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    md_path.write_text(markdown_report(report), encoding="utf-8")
    (Path(__file__).with_name("latest_evaluation_results.json")).write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    return report, json_path, md_path


def run_tests() -> int:
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"], cwd=ROOT
    )
    return result.returncode


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-name", default="final")
    parser.add_argument(
        "--quality", action="store_true", help="Run unit tests before evaluation"
    )
    args = parser.parse_args()
    if args.quality and run_tests() != 0:
        raise SystemExit(1)
    report, json_path, md_path = asyncio.run(evaluate(args.report_name))
    print(json.dumps(report["metrics"], indent=2))
    print(f"JSON report: {json_path}")
    print(f"Markdown report: {md_path}")
    if report["metrics"]["false_positive_rate"] >= 0.05:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
