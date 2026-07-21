# Iteration changelog

## Baseline

- Hypothesis: the existing harness could establish accuracy and latency.
- Result: rejected. It failed before loading cases and had no usable negative
  examples. See `reports/baseline.md`.

## Iteration 1 — deterministic isolation

- Regression tests: prompt units/tolerances, dangerous AST constructs, missing
  result, subprocess timeout, cache invalidation, and correct-dimensions plus
  missing-handle false-PASS case.
- Change: static validation, normalized criteria, isolated CadQuery worker,
  STEP-first export, topology/property extraction, and content-addressed geometry
  cache.
- Result on 33 cases: exact status accuracy 100%, FPR 0%, compile success 96.7%,
  warm p50 9.4 ms. One evaluator ground-truth bug and one stale cached-timing bug
  were found and fixed rather than accepted.

## Iteration 2 — startup and contracts

- Measurement: server import 7,136 ms with eager Torch/Transformers imports.
- Change: local generation became an optional extra and imports lazily; the
  package entry point now exists and includes `src`; MCP tools return explicit
  Pydantic schemas.
- Result: three final import measurements were 765.7, 738.2, and 745.9 ms
  (median 745.9 ms, 89.5% lower than the initial measurement).

## Iteration 3 — selective vision and final metrics

- Regression tests: four-view renderer, timeout forwarding, low-detail image
  payloads, one-call multi-criterion review, and independent criteria/render/model
  hashes.
- Change: Eevee/512 defaults, ISO plus three relevant orthogonal views, vision
  only for unresolved criteria, lazy STL, configurable model/timeout/cost rates.
- Offline result: vision correctly skipped; 0 calls, images, tokens, and cost.
  Final deterministic metrics are in `reports/final.md` and `reports/final.json`.

## Decisions retained

- `INCONCLUSIVE` remains distinct from `FAIL`; it is never promoted to `PASS`.
- Geometry cache is independent from criteria, render configuration, and vision
  model hashes.
- The legacy local generator remains experimental and optional because no
  reproducible generation-quality benchmark currently proves an advantage over
  host generation.
