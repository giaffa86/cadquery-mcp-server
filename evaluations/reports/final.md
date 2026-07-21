# CadQuery MCP evaluation report

Generated: 2026-07-21T10:35:28.350697+00:00
Dataset: 33 cases, deterministic/offline mode

| Metric | Result |
|---|---:|
| Compile success rate | 100.0% |
| Valid solid rate | 100.0% |
| Prompt adherence (resolved criteria) | 100.0% |
| Criterion coverage | 80.7% |
| Exact status accuracy | 100.0% |
| Binary accuracy | 100.0% |
| Precision / recall / F1 | 1.000 / 1.000 / 1.000 |
| False-positive / false-negative rate | 0.0% / 0.0% |
| Cold p50 / p95 | 1487.0 / 1667.8 ms |
| Warm p50 / p95 | 10.8 / 12.2 ms |
| Warm p50 reduction vs cold | 99.3% |
| Cache hit rate (warm) | 100.0% |
| Cold compile / export / analysis p50 | 4.5 / 6.7 / 6.6 ms |
| Vision calls / images / cost | 0 / 0 / $0.00 |

`INCONCLUSIVE` is treated as a negative decision, never as `PASS`. Prompt adherence
is scored criterion-by-criterion for criteria whose ground truth is deterministic;
`criterion_coverage` reports the unresolved share separately.
