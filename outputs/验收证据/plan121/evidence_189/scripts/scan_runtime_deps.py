#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""第 1 步只读扫描：注释/文档字符串的运行期依赖、工具指令、注释独有知识。

用法：python scan_runtime_deps.py <仓库根> <输出目录>
输出：runtime_deps.json、runtime_deps.md（同内容可读版）
"""
from __future__ import annotations

import ast
import io
import json
import re
import subprocess
import sys
import tokenize
from pathlib import Path

PY_PATTERNS = {
    "dunder_doc": re.compile(r"\.__doc__|__doc__\s*="),
    "inspect_read": re.compile(r"inspect\.(getdoc|getsource|getfile|getmembers)"),
    "doctest": re.compile(r"\bdoctest\b"),
    "ast_get_docstring": re.compile(r"get_docstring\("),
    "pydoc": re.compile(r"\bpydoc\b|\bhelp\("),
    "source_read": re.compile(r"read_text\(|\.readlines\(|open\([^)]*\.py"),
}
DIRECTIVE = re.compile(
    r"#\s*(noqa|type:\s*ignore|pragma:\s*no\s*(cover|branch)|pylint|pyright|nosec|mypy:|ruff:|isort:|fmt:\s*(off|on)|pytest:|"
    r"LINT|pyre-ignore|pytype:|coverage:|docformatter:|yapf:|noinspection|NOSONAR)")
BANNER = re.compile(r"^\s*#\s*[-=*#]{3,}.*[-=*#]{3,}\s*$")
KNOWLEDGE_KEYS = ("回滚", "依据", "门槛", "标定", "校准", "裁定", "实测", "验收", "报告", "证据", "理由", "因为", "避免", "否则", "默认")

TRACKED = subprocess.run(["git", "-c", "core.quotepath=false", "ls-files"], capture_output=True,
                         text=True, encoding="utf-8", check=True).stdout.splitlines()


def read(rel: str) -> str:
    return (REPO / rel).read_text(encoding="utf-8")


def comment_blocks(rel: str):
    """产出 (lineno, text, kind)；kind = 'doc' | 'hash'。"""
    source = read(rel)
    tree = ast.parse(source)
    doc_lines: set[int] = set()
    doc_entries = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant) \
                    and isinstance(node.body[0].value.value, str):
                expr = node.body[0]
                start, end = expr.lineno, expr.end_lineno or expr.lineno
                doc_entries.append((start, end, expr.value.value))
                doc_lines.update(range(start, end + 1))
    hash_entries = []
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type == tokenize.COMMENT:
            hash_entries.append((tok.start[0], tok.string))
    return doc_entries, hash_entries


def main() -> int:
    global REPO
    REPO = Path(sys.argv[1]).resolve()
    out = Path(sys.argv[2]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    kb_text = "\n".join(p.read_text(encoding="utf-8") for p in (REPO / "方案" / "知识库").glob("*.md"))

    # 1) 源码文本扫描：谁在读 .py 源码 / 读文档字符串
    source_readers = []
    doc_runtime_hits = []
    for rel in TRACKED:
        if not rel.endswith(".py"):
            continue
        text = read(rel)
        for lineno, line in enumerate(text.splitlines(), 1):
            for key, pat in PY_PATTERNS.items():
                if pat.search(line):
                    hit = {"file": rel, "line": lineno, "kind": key, "text": line.strip()[:200]}
                    if key == "source_read":
                        source_readers.append(hit)
                    else:
                        doc_runtime_hits.append(hit)
    # 只看产品包（前端/测试/脚本分开标）
    def bucket(rel: str) -> str:
        if rel.startswith("tests/"):
            return "tests"
        if rel.startswith(("gpt_researcher/", "backend/", "multi_agents/", "deep_agents/", "evals/")):
            return "product"
        return "scripts"

    doc_runtime_hits.sort(key=lambda h: (bucket(h["file"]), h["file"], h["line"]))
    source_readers.sort(key=lambda h: (bucket(h["file"]), h["file"], h["line"]))

    # 2) 工具指令注释（必须保留）
    directives = []
    for rel in TRACKED:
        if rel.endswith(".py"):
            _, hashes = comment_blocks(rel)
            for lineno, text in hashes:
                if DIRECTIVE.search(text):
                    directives.append({"file": rel, "line": lineno, "text": text.strip()[:200]})
        elif rel.endswith((".ts", ".tsx", ".js", ".jsx")):
            text = read(rel)
            for lineno, line in enumerate(text.splitlines(), 1):
                if re.search(r"//\s*(@ts-|eslint-disable|eslint-enable|eslint-ignore|prettier-ignore|@ts-expect-error)", line) \
                        or re.search(r"/\*\s*(@ts-|eslint-disable|prettier-ignore)", line):
                    directives.append({"file": rel, "line": lineno, "text": line.strip()[:200]})

    # 3) 注释里的知识性语句 + 是否能在知识库找到同一关键句（用数字/阈值标识粗匹配）
    knowledge_candidates = []
    for rel in TRACKED:
        if not (rel.endswith(".py") or rel.startswith(("gpt_researcher/", "backend/", "multi_agents/", "scripts/", "reranker/"))):
            continue
        if not rel.endswith(".py"):
            continue
        docs, hashes = comment_blocks(rel)
        entries = [(s, t, "doc") for s, e, t in docs] + [(ln, t, "hash") for ln, t in hashes]
        for lineno, text, kind in entries:
            if len(text.strip()) < 12:
                continue
            if not any(k in text for k in KNOWLEDGE_KEYS):
                continue
            # 抽取数字证据（阈值/时限/条数等），能在知识库找到则视为已迁移
            nums = re.findall(r"\d+(?:\.\d+)?", text)
            in_kb = any(n in kb_text for n in nums) if nums else None
            knowledge_candidates.append({
                "file": rel, "line": lineno, "kind": kind,
                "text": " ".join(text.strip().split())[:300],
                "numbers": nums[:8],
                "numbers_in_kb": in_kb,
            })

    result = {
        "doc_runtime_hits": doc_runtime_hits,
        "source_readers": source_readers,
        "directives": directives,
        "knowledge_candidates": knowledge_candidates,
    }
    (out / "runtime_deps.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")

    lines = []
    lines.append("# 运行期依赖与注释盘点（只读）\n")
    lines.append(f"- 文档字符串/源码读取类命中：{len(doc_runtime_hits)} 条（产品 {sum(1 for h in doc_runtime_hits if bucket(h['file'])=='product')}，"
                 f"测试 {sum(1 for h in doc_runtime_hits if bucket(h['file'])=='tests')}，脚本 {sum(1 for h in doc_runtime_hits if bucket(h['file'])=='scripts')}）")
    lines.append(f"- 直接读源码文本命中：{len(source_readers)} 条")
    lines.append(f"- 工具指令注释：{len(directives)} 条")
    lines.append(f"- 带知识关键词的注释候选：{len(knowledge_candidates)} 条\n")
    for title, key in (("文档字符串/源码读取命中", "doc_runtime_hits"), ("直接读源码文本命中", "source_readers")):
        lines.append(f"## {title}\n")
        for h in result[key]:
            lines.append(f"- [{bucket(h['file'])}] `{h['file']}:{h['line']}` ({h['kind']}) {h['text']}")
        lines.append("")
    lines.append("## 工具指令注释（必须保留）\n")
    from collections import Counter
    cnt = Counter(d["file"].split("/")[0] for d in directives)
    lines.append(f"按顶层：{dict(cnt)}\n")
    (out / "runtime_deps.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"doc_runtime_hits": len(doc_runtime_hits), "source_readers": len(source_readers),
                      "directives": len(directives), "knowledge_candidates": len(knowledge_candidates)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
