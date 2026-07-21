# MCP Server for CAD Verification

This directory contains the MCP (Model Context Protocol) server that exposes
CadQuery generation and verification tools for Codex and other MCP clients.

## Setup Instructions

### Install Dependencies
```bash
uv sync
```

The project currently does not define an optional dependency extra named `cad`.
Do not use `uv sync --extra cad` unless `pyproject.toml` is updated with a
matching `[project.optional-dependencies]` entry.

### Run the MCP Server
```bash
uv run python server.py
```

### Test with MCP Inspector (Interactive)
```bash
uv run mcp dev server.py
```

### Run Unit Tests
```bash
uv run python -m unittest discover -s tests -v
```

The unit tests avoid live CadQuery, Blender, and OpenAI calls by mocking
external geometry and API boundaries.

### Run CadQuery Integration Test (Opt-In)
```powershell
$env:CADQUERY_MCP_RUN_INTEGRATION = "1"
uv run python -m unittest tests.test_cadquery_integration -v
Remove-Item Env:\CADQUERY_MCP_RUN_INTEGRATION
```

The integration test runs real CadQuery verification in a subprocess. On
Windows, the child process suppresses native crash dialogs so OpenCascade
shutdown failures are reported as test failures instead of blocking the
desktop. If the test prints a PASS result and then fails with `0xC0000005`,
verification completed but the native CadQuery/OpenCascade stack crashed during
interpreter shutdown.

`evaluations/evaluate_verify.py` is still legacy: it expects an extracted
`evaluations/test_cases` directory and references the old render script path.

## MCP Server Features

The current implementation includes:

- **FastMCP server**: `server.py` defines the MCP tools.
- **Root-level logging**: Logs are written to `mcp_server.log` beside
  `server.py`.
- **File validation**: Verification checks that the input exists and is a
  Python file.
- **Fast geometry checks**: Criteria containing dimensions like `10x10x10 mm`
  can be verified with CadQuery bounding boxes without Blender or OpenAI.
- **Rendered visual verification**: When the fast path is not enough, the server
  generates STL output, renders PNG views with Blender, and verifies the images
  with OpenAI.
- **Code generation**: `generate_cad_query` uses a HuggingFace model to generate
  CadQuery code from natural language descriptions.

## MCP Server Status

### Verification Tool

`verify_cad_query` is implemented. It calls
`src.verify_helper.verify_model`, which currently:

1. Validates the input file path and `.py` suffix.
2. Uses a fast CadQuery bounding-box check when the criteria contains explicit
   three-axis dimensions.
3. Generates an STL file from the CadQuery script when deeper verification is
   needed.
4. Generates PNG views through Blender.
5. Sends the rendered views to OpenAI `o4-mini` for structured PASS/FAIL
   verification.

Verification may require:

- CadQuery dependencies installed by `uv sync`.
- Blender on `PATH`, a valid `BLENDER_EXECUTABLE`, or the Windows default path
  used in `src/generate_png_views.py`.
- `OPENAI_API_KEY` when the verification falls through to the OpenAI image
  analysis path.

CadQuery scripts should define `result` and should normally call
`show_object(result)`. Some verification criteria may explicitly require the
script to end with `show_object(result)`.

### Code Generation Tool

`generate_cad_query` is implemented in `server.py` using the HuggingFace model
`ricemonster/codegpt-small-sft`:

- The model and tokenizer are loaded lazily on first use.
- `description` and optional `parameters` are combined into the prompt.
- The tool returns `SUCCESS` with `generated_code`, or `ERROR` with a message.
- Generated code may still need human review before use.

## Tool Usage

### Verification Tool

The server provides a `verify_cad_query` tool with two parameters:

- **`file_path`**: Path to the CadQuery Python file to verify.
- **`verification_criteria`**: Description of what to verify, such as
  `"coffee mug with handle, 10cm height, 8cm diameter"`.

Example:
```python
verify_cad_query(
    file_path="evaluations/test_models/coffee_mug.py",
    verification_criteria="coffee mug with handle, 10cm height, 8cm diameter",
)
```

Returns:

- `status`: `PASS` or `FAIL`
- `reasoning`: Verification explanation
- `criteria`: Original verification criteria

### Code Generation Tool

The server provides a `generate_cad_query` tool with two parameters:

- **`description`**: Natural language description of the desired 3D model.
- **`parameters`**: Optional specific dimensions or constraints.

Example:
```python
generate_cad_query(
    description="simple box",
    parameters="10x10x10 mm",
)
```

Returns:

- `status`: `SUCCESS` or `ERROR`
- `message`: Status description
- `generated_code`: Generated CadQuery Python script, when successful
- `description`: Original description
- `parameters`: Original parameters
