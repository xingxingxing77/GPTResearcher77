#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""删除所有文档字符串与普通注释，只保留工具指令与编码/shebang 行。"""
from __future__ import annotations

import ast
import io
import re
import subprocess
import sys
import tokenize
from pathlib import Path

DIRECTIVE = re.compile(
    r"#\s*(noqa\b|type:\s*ignore|pragma:\s*no\s*(cover|branch)|pylint:|pyright:|nosec\b|mypy:|ruff:|isort:|fmt:\s*(off|on)|pytest:|LINT|pyre-|pytype:|coverage:|noinspection|NOSONAR)"
)
KEEP_LINE = re.compile(r"^\s*#\s*(-\*-\s*coding|!\/usr\/bin|!\/usr\/bin\/env)")
DOC_NODES = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


def strip_source(src: str) -> str:
    tree = ast.parse(src)
    lines = src.splitlines(keepends=True)
    nl = "\r\n" if "\r\n" in src else "\n"
    remove = set()
    replace_pass: dict[int, str] = {}

    # 1) docstrings
    for node in ast.walk(tree):
        if isinstance(node, DOC_NODES) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                start = first.lineno
                end = first.end_lineno or start
                if isinstance(node, ast.Module):
                    for i in range(start, end + 1):
                        remove.add(i)
                elif len(node.body) == 1:
                    indent = re.match(r"[ \t]*", lines[start - 1]).group(0)
                    replace_pass[start] = f"{indent}pass{nl}"
                    for i in range(start + 1, end + 1):
                        remove.add(i)
                else:
                    for i in range(start, end + 1):
                        remove.add(i)

    # 2) comments via tokenize
    cutoff: dict[int, int] = {}  # lineno -> cut column
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type != tokenize.COMMENT:
            continue
        ln = tok.start[0]
        text = tok.string
        if DIRECTIVE.search(text) or KEEP_LINE.match(lines[ln - 1]):
            continue
        line = lines[ln - 1]
        before = line[:tok.start[1]]
        if before.strip() == "":
            remove.add(ln)
        else:
            cutoff[ln] = len(before.rstrip())

    out = []
    for i, line in enumerate(lines, 1):
        if i in remove:
            continue
        if i in replace_pass:
            out.append(replace_pass[i])
            continue
        if i in cutoff:
            out.append(line[:cutoff[i]] + nl)
        else:
            out.append(line)
    text = "".join(out)
    text = re.sub(r"\n{4,}", "\n\n\n", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    ast.parse(text)
    return text


def main() -> int:
    repo = Path(sys.argv[1]).resolve()
    changed = removed_lines = 0
    for line in subprocess.run(["git", "-c", "core.quotepath=false", "ls-files", "*.py"], cwd=repo,
                               capture_output=True, text=True, encoding="utf-8").stdout.splitlines():
        if not (line.startswith(("gpt_researcher/", "backend/", "multi_agents/", "deep_agents/",
                                 "scripts/", "reranker/", "tests/")) or line in ("main.py", "cli.py")):
            continue
        if "/legacy/" in line or line.startswith("scripts/reorg/") or line.startswith("outputs/"):
            continue
        p = repo / line
        raw = p.read_bytes()
        src = raw.decode("utf-8")
        new = strip_source(src)
        if new != src:
            p.write_bytes(new.encode("utf-8"))
            changed += 1
            removed_lines += len(src.splitlines()) - len(new.splitlines())
    print(f"strip_all_comments changed={changed} removed_lines={removed_lines}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
