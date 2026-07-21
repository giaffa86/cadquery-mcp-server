# CadQuery MCP Server

An MCP server for controlled CadQuery execution, deterministic geometry analysis,
selective visual verification, and STEP/STL export. It is designed to reject
unsupported claims: an unverified hard criterion produces `INCONCLUSIVE`, never a
convenient `PASS`.

## Results

The checked-in offline evaluation contains 33 positive, negative, ambiguous,
contradictory, invalid, and near-pair cases.

| Metric | Initial baseline | Final |
|---|---:|---:|
| Runnable evaluation | No (startup error) | Yes, 33 cases |
| Automatic tests | 14 passed, 1 skipped | 31 passed + 2 real integrations |
| Server import | 7,136 ms | 746 ms median |
| Compile success | N/A | 100% |
| Prompt adherence | N/A | 100% resolved criteria |
| False-positive rate | N/A (no negatives) | 0% |
| Warm p50 / p95 | N/A | 10.8 / 12.2 ms |

| Metric | Final |
|---|---:|
| Compile success on valid scripts | 100% |
| Valid solid rate | 100% |
| Prompt adherence on resolved criteria | 100% |
| Exact status accuracy | 100% |
| False-positive / false-negative rate | 0% / 0% |
| Warm p50 / p95 | 10.8 / 12.2 ms |
| Cache hit rate on eligible warm cases | 100% |

See [the final Markdown report](evaluations/reports/final.md), [raw JSON](evaluations/reports/final.json),
and [baseline limitations](evaluations/reports/baseline.md). The deterministic
criterion coverage is 80.7%; unresolved feature detectors are reported separately
instead of being counted as correct. The original evaluation could not run, so no
same-suite before/after end-to-end claim is made. Server import fell from 7,136 ms
to a 746 ms median with the same command after generation imports became lazy.

## Install and run

Core verification does not require Torch or Transformers.

```bash
uv sync
uv run python server.py
```

Install the experimental local generator only when needed:

```bash
uv sync --extra generation
```

The package exposes a working console entry point:

```bash
uv run cadquery-mcp-server
```

For an installed client configuration, install the project and use the portable
example in `claude_desktop_config.json`:

```bash
uv tool install .
```

## One reproducible quality command

```bash
uv run python -m evaluations.evaluate --quality --report-name final
```

This runs unit tests, then a cold and warm real-CadQuery evaluation. Other useful
commands are:

```bash
uv run ruff check server.py src tests evaluations
uv run python -m unittest discover -s tests -v
uv run python -m evaluations.evaluate --report-name final
```

Real integration tests are opt-in locally and enabled in CI:

```powershell
$env:CADQUERY_MCP_RUN_INTEGRATION = "1"
uv run python -m unittest tests.test_cadquery_integration -v
Remove-Item Env:\CADQUERY_MCP_RUN_INTEGRATION
```

## Verification architecture

1. **Prompt normalization** preserves the original text, converts explicit units
   to millimetres, extracts tolerances and hard criteria, and records ambiguity or
   contradiction without inventing values.
2. **Static validation** parses the AST, limits imports, rejects dangerous calls,
   checks syntax, and requires a result object before execution.
3. **Controlled execution** copies the script to a temporary cache workspace and
   runs a bounded child process. stdout, stderr, exit code, timeout, and duration
   stay out of MCP stdout. The primary artifact is STEP.
4. **Deterministic analysis** records bounding box, volume, area, centre of mass,
   solids, shells, faces, edges, vertices, validity, and disconnected bodies.
5. **Selective vision** is considered only for unresolved criteria. It lazily
   creates STL, renders ISO/front/right/top at 512 px with Eevee, and sends all
   unresolved visual criteria in one low-detail request. Vision is explicitly
   instructed not to claim dimensional measurements.
6. **Aggregation** returns evidence per criterion and one of `PASS`, `FAIL`,
   `INCONCLUSIVE`, or `ERROR`.

Geometry is cached by script bytes, CadQuery version, Python version, and cache
schema. Criteria, rendering, and vision model use separate hashes, so changing a
tolerance does not recompile the shape.

## MCP tools

### `verify_cad_query`

Inputs:

- `file_path`: CadQuery Python file. Relative paths resolve from the repository.
- `verification_criteria`: natural-language constraints with explicit units when
  dimensions matter.

The Pydantic-derived MCP `outputSchema` includes overall status, adherence score,
per-criterion expected/detected values, tolerance, method, evidence, confidence,
geometry properties, compilation errors, artifacts, phase timings, cache use,
diagnostics, and minimal correction suggestions. FastMCP returns structured
content while retaining its text serialization for older clients.

### `export_cad_query`

Exports `step` and/or `stl` in an isolated subprocess. Optional preview rendering
uses the configured Blender engine, resolution, and timeout. Parameters include
`file_path`, `output_dir`, `formats`, `generate_preview`, `image_size`, and
`timeout_seconds`.

### `generate_cad_query`

Experimental optional wrapper around `ricemonster/codegpt-small-sft`. It is not
loaded at server startup and is not part of verification. No reproducible local
benchmark currently proves that it outperforms host-model generation, so it is
not recommended as the default generation path.

## Configuration

All settings are environment variables; no machine-specific executable path is
required.

| Variable | Default | Purpose |
|---|---:|---|
| `CADQUERY_MCP_EXECUTION_TIMEOUT` | `30` | CadQuery worker timeout (seconds) |
| `CADQUERY_MCP_CACHE_DIR` | `$PWD/.cache/verification` | Content-addressed cache |
| `CADQUERY_MCP_VISION_MODE` | `auto` | `auto`, `off`, or `always` |
| `BLENDER_EXECUTABLE` | `blender` | Blender command/path |
| `CADQUERY_MCP_RENDER_TIMEOUT` | `60` | Blender/API bound (seconds) |
| `CADQUERY_MCP_RENDER_RESOLUTION` | `512` | Square preview size |
| `CADQUERY_MCP_RENDER_ENGINE` | `BLENDER_EEVEE_NEXT` | Blender engine |
| `CADQUERY_MCP_OPENAI_MODEL` | `o4-mini` | Vision model |
| `OPENAI_API_KEY` | unset | Enables vision in `auto` mode |
| `CADQUERY_MCP_OPENAI_INPUT_COST_PER_MILLION` | `0` | Configurable cost estimate |
| `CADQUERY_MCP_OPENAI_OUTPUT_COST_PER_MILLION` | `0` | Configurable cost estimate |
| `CADQUERY_MCP_LOG_LEVEL` | `INFO` | stderr/file log level |
| `CADQUERY_MCP_LOG_FILE` | `$PWD/mcp_server.log` | Optional diagnostic log |

When pricing rates remain zero, cost is reported as zero rather than silently
assuming a vendor price. Set current rates in the runtime environment when cost
accounting is required.

## CadQuery script contract

Use only `cadquery` and `math` imports. Assign the final model to `result`; a
`show_object(result)` call is accepted but not required.

```python
import cadquery as cq

length_mm = 30
width_mm = 20
height_mm = 5
result = cq.Workplane("XY").box(length_mm, width_mm, height_mm)
```

## Current limits and backlog

Ordered by expected impact:

1. Add deterministic cylindrical-face/raycast detectors for through/blind holes,
   cavities, and wall thickness; these account for most unresolved criteria.
2. Add reflected-volume symmetry and fillet/chamfer surface classification.
3. Build a separate host-vs-local generation benchmark before promoting or
   removing the optional generator.
4. Add a live Blender/OpenAI evaluation lane with a controlled key and repeat
   non-deterministic cases at least three times; offline CI intentionally makes no
   network calls.
5. Add OS-level CPU/memory sandboxing. The current AST policy, temporary working
   directory, timeout, and child process reduce risk but are not a security
   boundary against a hostile Python interpreter exploit.
