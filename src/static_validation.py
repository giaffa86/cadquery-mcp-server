"""Fast AST checks performed before any CadQuery execution."""

from __future__ import annotations

import ast
from pathlib import Path

ALLOWED_IMPORT_ROOTS = {"cadquery", "math"}
FORBIDDEN_CALLS = {"eval", "exec", "compile", "open", "__import__"}
FORBIDDEN_MODULES = {
    "asyncio",
    "ctypes",
    "http",
    "os",
    "pathlib",
    "requests",
    "shutil",
    "socket",
    "subprocess",
    "urllib",
}


class StaticValidation:
    def __init__(self, errors: list[str], warnings: list[str], has_result: bool):
        self.errors = errors
        self.warnings = warnings
        self.has_result = has_result

    @property
    def valid(self) -> bool:
        return not self.errors


def validate_script(path: Path) -> StaticValidation:
    errors: list[str] = []
    warnings: list[str] = []
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
    except (OSError, UnicodeError, SyntaxError) as exc:
        return StaticValidation([f"Python syntax/read error: {exc}"], [], False)

    has_result = False
    has_show_object = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            has_result |= any(
                isinstance(target, ast.Name) and target.id == "result"
                for target in targets
            )
        elif isinstance(node, ast.Import | ast.ImportFrom):
            names = (
                [alias.name for alias in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
            )
            for name in names:
                root = name.split(".", 1)[0]
                if root in FORBIDDEN_MODULES or root not in ALLOWED_IMPORT_ROOTS:
                    errors.append(f"Import is not allowed in a CAD model: {name}")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                if node.func.id == "show_object":
                    has_show_object = True
                if node.func.id in FORBIDDEN_CALLS:
                    errors.append(f"Dangerous call is not allowed: {node.func.id}()")
            elif isinstance(node.func, ast.Attribute) and isinstance(
                node.func.value, ast.Name
            ):
                if node.func.value.id in FORBIDDEN_MODULES:
                    errors.append(
                        f"Call through forbidden module is not allowed: {node.func.value.id}.{node.func.attr}()"
                    )

    if not has_result and not has_show_object:
        errors.append("Script must assign 'result' or call show_object(...).")
    elif not has_result:
        warnings.append("Script does not assign the conventional 'result' variable.")
    return StaticValidation(list(dict.fromkeys(errors)), warnings, has_result)
