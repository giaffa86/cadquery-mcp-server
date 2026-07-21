# Baseline report

Captured on 2026-07-21 before optimization.

| Check | Baseline |
|---|---:|
| Unit tests | 14 passed, 1 skipped, 0.065 s |
| Reproducible evaluation | ERROR before case loading |
| Server import | 7,136 ms |
| Same-suite accuracy / FPR / adherence | Not measurable |

The evaluator failed on Windows `cp1252` output, expected an unextracted
`test_cases` directory, called the async MCP tool without `await`, and referenced
a removed renderer. The checked-in historical result contained 23 positive
labels and no negative labels, so its 82.6% accuracy cannot measure false
positives and is not comparable to the final 33-case suite.

No end-to-end baseline speedup is claimed from that artifact. Startup before and
after uses the same `Measure-Command { python -c "import server" }` command.
