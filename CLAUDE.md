# CadQuery MCP developer guide

Use `uv sync` for the core server. Torch/Transformers are optional and installed
only with `uv sync --extra generation`.

## Commands

```bash
uv run python server.py
uv run mcp dev server.py
uv run python -m unittest discover -s tests -v
uv run python -m evaluations.evaluate --quality --report-name final
uv run ruff check server.py src tests evaluations
```

The opt-in integration suite uses real CadQuery:

```powershell
$env:CADQUERY_MCP_RUN_INTEGRATION = "1"
uv run python -m unittest tests.test_cadquery_integration -v
Remove-Item Env:\CADQUERY_MCP_RUN_INTEGRATION
```

## Architecture and invariants

- `src/prompt_normalizer.py` extracts only explicit millimetre-normalized facts.
- `src/static_validation.py` rejects syntax, imports, and calls outside the CAD
  policy before execution.
- `src/geometry_executor.py` runs `src/geometry_worker.py` in a bounded child,
  emits STEP, and caches geometry independently of criteria.
- `src/verify_helper.py` evaluates every recognized criterion and aggregates
  `PASS`, `FAIL`, `INCONCLUSIVE`, or `ERROR`.
- `src/generate_png_views.py` renders only four 512 px Eevee views by default.
- `src/openai_verifier.py` sends one low-detail request for unresolved visual
  criteria only.
- `src/models.py` is the stable Pydantic/MCP output contract.

A hard failed criterion forces `FAIL`. A hard unresolved criterion forces
`INCONCLUSIVE`; it must never become `PASS`. Dimensions available from geometry
must never be estimated from images. MCP stdout is reserved for the transport;
diagnostics go to stderr and `mcp_server.log`.

## Change discipline

Every behavioral change starts with a regression case or measurement. Run the
complete deterministic quality command after each retained iteration. Do not
compare the historical 23-case artifact to the final suite: it had no negative
labels and the baseline evaluator could not execute. Record iteration decisions
in `evaluations/ITERATIONS.md` and add real failures to `evaluations/cases.json`.

See `README.md` for configuration, tool contracts, final metrics, limitations,
and the prioritized backlog.
