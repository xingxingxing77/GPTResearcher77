#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""生成 Python 文件的可执行结构快照（去掉文档字符串的语法树）。

目的：注释重构只允许改注释与文档字符串。把每个文件的语法树去掉文档字符串后
惯序列化并计算 SHA-256，前后一致即证明可执行结构未变。行尾注释本来就不进
语法树。用法：
  python snapshot_structure.py <仓库根> <输出json>
"""
from __future__ import annotations

import ast
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOTS = ("gpt_researcher", "backend", "multi_agents", "deep_agents", "evals", "scripts",
         "reranker", "tests")

DOC_HOLDERS = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


def strip_docstrings(tree: ast.AST) -> ast.AST:
    for node in ast.walk(tree):
        if isinstance(node, DOC_HOLDERS) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                node.body = node.body[1:] or [ast.Pass()]
    return tree


def normalize_dumps(tree: ast.AST) -> str:
    return ast.dump(tree, annotate_fields=True, include_attributes=False)


def tracked_files(repo: Path) -> list[str]:
    out = subprocess.run(["git", "-c", "core.quotepath=false", "ls-files", "*.py"],
                         cwd=repo, capture_output=True, text=True, encoding="utf-8", check=True)
    files = []
    for line in out.stdout.splitlines():
        if line.startswith(ROOTS) or line in {"main.py", "cli.py"}:
            files.append(line)
    return sorted(files)


def main() -> int:
    repo = Path(sys.argv[1]).resolve()
    out_path = Path(sys.argv[2]).resolve()
    result = {}
    for rel in tracked_files(repo):
        path = repo / rel
        if not path.exists():
            result[rel] = {"missing": True}
            continue
        try:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=rel)
        except (SyntaxError, UnicodeDecodeError) as exc:
            result[rel] = {"error": f"{type(exc).__name__}: {exc}"}
            continue
        stripped = strip_docstrings(tree)
        dump = normalize_dumps(stripped)
        result[rel] = {
            "lines": len(source.splitlines()),
            "ast_sha256": hashlib.sha256(dump.encode("utf-8")).hexdigest(),
            "ast_bytes": len(dump),
        }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                        encoding="utf-8")
    print(f"snapshot files={len(result)} -> {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
