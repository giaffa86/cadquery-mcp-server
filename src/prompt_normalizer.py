"""Conservative prompt normalization for deterministic CAD checks."""

from __future__ import annotations

import re

from .models import CriterionSpec, NormalizedPrompt

NUMBER = r"(?:\d+(?:\.\d+)?)"
UNIT = r"(?:mm|millimeters?|cm|centimeters?|inches?|inch|in|\")"
TRIPLET_RE = re.compile(
    rf"(?P<x>{NUMBER})\s*(?:x|×|by)\s*(?P<y>{NUMBER})\s*(?:x|×|by)\s*"
    rf"(?P<z>{NUMBER})\s*(?P<unit>{UNIT})\b",
    re.IGNORECASE,
)
TOLERANCE_RE = re.compile(
    rf"(?:±|\+/-|tolerance(?:\s+of)?|tol(?:erance)?[=:]?)\s*(?P<value>{NUMBER})\s*(?P<unit>{UNIT})\b",
    re.IGNORECASE,
)
UNITLESS_TRIPLET_RE = re.compile(
    rf"(?P<x>{NUMBER})\s*(?:x|×|by)\s*(?P<y>{NUMBER})\s*(?:x|×|by)\s*(?P<z>{NUMBER})(?!\s*{UNIT})",
    re.IGNORECASE,
)


def to_mm(value: float, unit: str) -> float:
    normalized = unit.lower()
    if normalized.startswith("mm") or normalized.startswith("millimeter"):
        return value
    if normalized.startswith("cm") or normalized.startswith("centimeter"):
        return value * 10.0
    if normalized in {"in", "inch", "inches", '"'}:
        return value * 25.4
    raise ValueError(f"Unsupported unit: {unit}")


def normalize_prompt(prompt: str) -> NormalizedPrompt:
    """Extract only explicit facts; missing values are never inferred."""
    normalized = NormalizedPrompt(original=prompt)
    tolerance_match = TOLERANCE_RE.search(prompt)
    tolerance_mm = None
    if tolerance_match:
        tolerance_mm = to_mm(
            float(tolerance_match.group("value")), tolerance_match.group("unit")
        )

    triplet = TRIPLET_RE.search(prompt)
    if triplet:
        unit = triplet.group("unit")
        expected = tuple(to_mm(float(triplet.group(axis)), unit) for axis in "xyz")
        normalized.criteria.append(
            CriterionSpec(
                id="bounding_box",
                description="overall bounding box dimensions",
                kind="bounding_box",
                expected=expected,
                tolerance_mm=tolerance_mm,
                orientation_sensitive=bool(
                    re.search(
                        r"\b(?:along|axis|x-axis|y-axis|z-axis|oriented)\b",
                        prompt,
                        re.I,
                    )
                ),
            )
        )
    elif UNITLESS_TRIPLET_RE.search(prompt):
        normalized.ambiguities.append(
            "Three-axis dimensions were provided without an explicit unit."
        )

    solid_match = re.search(
        r"\b(?P<count>\d+)\s+(?:separate\s+)?(?:solid|body|bodies|solids)\b",
        prompt,
        re.I,
    )
    if solid_match:
        count = int(solid_match.group("count"))
        normalized.criteria.append(
            CriterionSpec(
                id="solid_count",
                description="number of solids",
                kind="solid_count",
                expected=count,
            )
        )

    if re.search(r"\bvalid\s+(?:solid|shape|geometry)\b", prompt, re.I):
        normalized.criteria.append(
            CriterionSpec(
                id="valid_shape",
                description="valid shape",
                kind="validity",
                expected=True,
            )
        )

    feature_patterns = {
        "through_hole": r"\bthrough[ -]hole\b",
        "blind_hole": r"\bblind[ -]hole\b",
        "cavity": r"\b(?:cavity|hollow)\b",
        "handle": r"\bhandle\b",
        "oval": r"\boval\b",
        "elliptical": r"\belliptical\b",
        "fillet": r"\bfillet\b",
        "chamfer": r"\bchamfer\b",
        "symmetry": r"\bsymmetr(?:y|ic)\b",
        "pattern": r"\bpattern\b",
        "bracket": r"\bbracket\b",
        "snap_fit": r"\bsnap[ -]fit\b",
    }
    visual_terms = [
        term
        for term, pattern in feature_patterns.items()
        if re.search(pattern, prompt, re.I)
    ]
    for term in visual_terms:
        normalized.criteria.append(
            CriterionSpec(
                id=f"feature_{term}",
                description=f"required feature: {term}",
                kind="feature",
                expected=True,
                automatically_verifiable=False,
            )
        )
        normalized.non_verifiable.append(
            f"Feature '{term}' requires a dedicated geometric detector or visual evidence."
        )

    contradictory = re.search(
        r"\b(?:both|simultaneously)\b.*\bsolid\b.*\bhollow\b", prompt, re.I
    )
    if contradictory:
        normalized.contradictions.append(
            "The prompt requires the same model to be both solid and hollow."
        )

    if not normalized.criteria:
        normalized.ambiguities.append(
            "No deterministic geometric criterion with explicit units was recognized."
        )
    return normalized
