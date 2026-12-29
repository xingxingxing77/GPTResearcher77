#!/usr/bin/env python
# -*- coding: utf-8 -*-
from __future__ import annotations

import ast
import io
import re
import subprocess
import sys
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCAN_ROOTS = ("gpt_researcher", "backend", "multi_agents", "deep_agents", "scripts", "reranker", "tests")
SKIP_PARTS = ("legacy", "__pycache__")
SKIP_PREFIXES = ("scripts/reorg/", "outputs/")

DIRECTIVE_RE = re.compile(
    r"^#\s*(noqa\b|type:\s*ignore\b|pragma:\s*no\s*(cover|branch)\b|pylint:\s|pyright:\s|nosec\b|"
    r"mypy:\s|ruff:\s|isort:\s|fmt:\s*(off|on)\b|pytest:\s|LINT\b|pyre-|pytype:\s|coverage:\s|"
    r"noinspection\b|NOSONAR)",
    re.IGNORECASE,
)
SHEBANG_RE = re.compile(r"^#!")
CODING_RE = re.compile(r"^#\s*-\*-\s*coding[:=]|^#\s*coding[:=]")


def git(args: list[str]) -> str:
    return subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=ROOT,
                          capture_output=True, text=True, encoding="utf-8").stdout


def current_files() -> list[str]:
    tracked = git(["ls-files", "*.py"]).splitlines()
    untracked = git(["ls-files", "--others", "--exclude-standard", "*.py"]).splitlines()
    out = []
    for f in sorted(set(tracked) | set(untracked)):
        if f in ("main.py", "cli.py"):
            out.append(f)
            continue
        if not f.startswith(SCAN_ROOTS):
            continue
        if f.startswith(SKIP_PREFIXES):
            continue
        if any(part in SKIP_PARTS for part in f.split("/")):
            continue
        out.append(f)
    return out


def allowed_comment(text: str) -> bool:
    return bool(DIRECTIVE_RE.match(text) or SHEBANG_RE.match(text) or CODING_RE.match(text))


def check_file(file: str, text: str) -> list[dict]:
    violations: list[dict] = []
    try:
        tree = ast.parse(text, filename=file)
    except SyntaxError as exc:
        return [{"file": file, "line": exc.lineno or 0, "rule": "parse_error",
                 "message": f"无法解析：{exc.msg}"}]
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                owner = getattr(node, "name", "<module>")
                violations.append({"file": file, "line": first.lineno, "rule": "docstring",
                                   "message": f"禁止文档字符串（{type(node).__name__} {owner}）；说明写知识库方案/知识库/"})
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT and not allowed_comment(tok.string):
                violations.append({"file": file, "line": tok.start[0], "rule": "comment",
                                   "message": f"禁止普通注释：{tok.string.strip()[:120]}"})
    except tokenize.TokenError:
        pass
    return violations


def main() -> int:
    files = current_files()
    violations: list[dict] = []
    for file in files:
        try:
            text = (ROOT / file).read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError):
            continue
        violations.extend(check_file(file, text))
    if violations:
        print("COMMENT_SYNC_CHECK_FAILED")
        for v in violations:
            print(f"- [{v['rule']}] {v['file']}:{v['line']} {v['message']}")
        print(f"共 {len(violations)} 项违规（文档字符串与普通注释一律禁止；仅允许工具指令、shebang 与编码声明）")
        return 1
    print(f"COMMENT_SYNC_CHECK_OK files={len(files)} violations=0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
