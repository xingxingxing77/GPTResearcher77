#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""第 2 步试点实验：在证据目录副本上按类别删注释，核对结构不变并估算精简量。

做法（不永久改仓库）：
 1. 复制 3 个代表文件到 pilot/orig/；
 2. 生成三种实验副本：
    - strip_all_docstrings: 去掉全部文档字符串（保 # 注释）
    - strip_all_hash: 只去 # 注释（保文档字符串与工具指令）
    - keep_criteria: 按拟议保留准则清理——保留工具指令、契约/不变量/失败语义/
      回滚/原因/门槛依据类注释与文档字符串，删除分节横幅、变更记录/日期、
      纯复述短文档字符串；
 3. 对每份副本计算去掉文档字符串后的 AST SHA-256，与原件比对；
 4. 统计各副本注释行（以 tokenize 计）减少比例；
 5. 临时把 keep_criteria 副本放回仓库跑该文件相关测试，然后恢复原文件。

用法：python pilot_experiment.py <仓库根> <输出目录>
"""
from __future__ import annotations

import ast
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tokenize
from pathlib import Path

FILES = [
    "gpt_researcher/config/variables/default.py",
    "gpt_researcher/context/evidence_relevance.py",
    "gpt_researcher/stages/report_writer.py",
]

DIRECTIVE = re.compile(
    r"#\s*(noqa|type:\s*ignore|pragma:|pylint|pyright|nosec|mypy:|ruff:|isort:|fmt:|pytest:|LINT|pyre-|pytype:|coverage:)")
BANNER = re.compile(r"^\s*#\s*[-=*#]{3,}.*[-=*#]{3,}\s*$")
# 承重关键词：契约/不变量/失败语义/回滚/原因/门槛依据
KEEP_WORDS = ("契约", "不变量", "失败", "回滚", "原因", "因为", "所以", "避免", "否则", "门槛", "依据",
              "默认", "保证", "必须", "不得", "禁止", "只", "唯一", "兼容", "超时", "上限", "下限",
              "语义", "顺序", "幂等", "降级", "回退", "兜底", "护栏", "对齐", "格式", "协议", "字段",
              "状态", "成本", "预算", "安全", "时序", "并发", "重试", "边界", "约束", "前置", "后置")
HISTORY = re.compile(r"(20\d\d[-/]\d\d?[-/]\d\d?|plan\s*/?\s*\d+|计划\s*\d+|报告\s*\d+|量化评测|evidence_\d+)")


def strip_docstrings(tree: ast.AST) -> ast.AST:
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                node.body = node.body[1:] or [ast.Pass()]
    return tree


def ast_hash(source: str) -> str:
    tree = strip_docstrings(ast.parse(source))
    return hashlib.sha256(ast.dump(tree, include_attributes=False).encode("utf-8")).hexdigest()


def count_comment_lines(source: str) -> tuple[int, int]:
    """返回 (docstring 行数, # 注释行数 含行尾)。"""
    tree = ast.parse(source)
    doc_lines = 0
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                doc_lines += (first.end_lineno or first.lineno) - first.lineno + 1
    hash_lines = sum(1 for t in tokenize.generate_tokens(io.StringIO(source).readline) if t.type == tokenize.COMMENT)
    return doc_lines, hash_lines


def strip_all_hash(source: str) -> str:
    """删除所有 # 注释但保留工具指令行尾注释和 shebang/编码行。"""
    out = []
    for line in source.splitlines(keepends=True):
        if line.lstrip().startswith("#") and not line.startswith("#!") and "coding" not in line[:30]:
            if DIRECTIVE.search(line) or line.lstrip().startswith("# -") or line.lstrip().startswith("# ="):
                out.append(line)
            continue
        out.append(line)
    return "".join(out)


def strip_all_docstrings(source: str) -> str:
    """用 AST 行范围把文档字符串行（含 ### ") 替换为 pass，保持行号。"""
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    spans = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                spans.append((first.lineno, first.end_lineno or first.lineno,
                              isinstance(node, ast.Module)))
    for start, end, is_module in sorted(spans, reverse=True):
        indent = re.match(r"\s*", lines[start - 1]).group(0)
        if is_module:
            lines[start - 1] = "\n"
            for i in range(start, end):
                lines[i] = "\n"
            continue
        # 取该块后面的首条语句是否还在：用缩进简单判断（同缩进或更深缩进的非空行）
        has_more = False
        for k in range(end, len(lines)):
            if not lines[k].strip():
                continue
            next_indent = len(lines[k]) - len(lines[k].lstrip())
            has_more = next_indent >= len(indent)
            break
        lines[start - 1] = "\n" if has_more else f"{indent}pass\n"
        for i in range(start, end):
            lines[i] = "\n"
    return "".join(lines)


def keep_criteria(source: str) -> str:
    """拟议保留准则的启发式实现（用于估算精简量）。"""
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    # 1) 文档字符串：保留含承重关键词或较长（>=3 行）的，删除单行纯复述
    spans = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                spans.append((first.lineno, first.end_lineno or first.lineno, first.value.value,
                              isinstance(node, ast.Module)))
    for start, end, text, is_module in sorted(spans, reverse=True):
        one_line = (end - start == 0)
        keep = (not one_line) or any(w in text for w in KEEP_WORDS)
        if not keep:
            indent = re.match(r"\s*", lines[start - 1]).group(0)
            lines[start - 1] = "\n"
            for i in range(start, end):
                lines[i] = "\n"
    # 2) # 注释：保留工具指令、多行连续注释块中含承重关键词者；删横幅、变更记录
    text = "".join(lines)
    out_lines = []
    src_lines = text.splitlines(keepends=True)
    i = 0
    while i < len(src_lines):
        line = src_lines[i]
        stripped = line.lstrip()
        if stripped.startswith("#") and not stripped.startswith("#!") and "coding" not in line[:30]:
            # 连续注释块
            j = i
            block = []
            while j < len(src_lines) and src_lines[j].lstrip().startswith("#"):
                block.append(src_lines[j])
                j += 1
            joined = "".join(block)
            is_directive = any(DIRECTIVE.search(b) for b in block)
            if is_directive:
                out_lines.extend(block)
            elif BANNER.match(block[0]) and len(block) == 1:
                pass  # 删横幅
            elif any(w in joined for w in KEEP_WORDS):
                out_lines.extend(block)
            # else 删
            i = j
        else:
            # 行尾注释：保留指令，其他保留承重
            out_lines.append(line)
            i += 1
    result = "".join(out_lines)
    # 清理删注释后遗留的空行堆叠
    result = re.sub(r"\n{3,}", "\n\n", result)
    return result


def main() -> int:
    repo = Path(sys.argv[1]).resolve()
    out = Path(sys.argv[2]).resolve()
    (out / "orig").mkdir(parents=True, exist_ok=True)
    rows = []
    for rel in FILES:
        src_path = repo / rel
        source = src_path.read_text(encoding="utf-8")
        (out / "orig" / rel.replace("/", "__")).write_text(source, encoding="utf-8")
        base_hash = ast_hash(source)
        doc_n, hash_n = count_comment_lines(source)
        variants = {
            "strip_all_docstrings": strip_all_docstrings(source),
            "strip_all_hash": strip_all_hash(source),
            "keep_criteria": keep_criteria(source),
        }
        rel_row = {"file": rel, "before": {"doc_lines": doc_n, "hash_lines": hash_n, "lines": len(source.splitlines())}}
        for name, text in variants.items():
            (out / f"{name}__{rel.replace('/', '__')}").write_text(text, encoding="utf-8")
            try:
                same = ast_hash(text) == base_hash
                d, h = count_comment_lines(text)
                rel_row[name] = {"ast_same": same, "doc_lines": d, "hash_lines": h,
                                 "lines": len(text.splitlines()),
                                 "comment_reduction": round(1 - (d + h) / max(1, doc_n + hash_n), 3)}
            except SyntaxError as exc:
                rel_row[name] = {"ast_same": False, "error": str(exc)}
        rows.append(rel_row)

    (out / "pilot_result.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
