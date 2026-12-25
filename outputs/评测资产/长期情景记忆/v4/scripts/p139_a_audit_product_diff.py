# -*- coding: utf-8 -*-
"""plan/69 §2.2：提交前审计——用各卷题面实词表反查产品代码改动 ＋ 形状审计（AGENTS §0.5.7）。

用法（提交前，审工作区相对 HEAD 的改动）：
    .venv/Scripts/python.exe p139_a_audit_product_diff.py --out outputs/验收证据/plan69/leak_audit_v3.json
提交后复核某段提交：
    .venv/Scripts/python.exe p139_a_audit_product_diff.py --range <起点>..HEAD --out ...

三项检查（只看新增行；新增行按语法解析结果分成 #注释 / 文档字符串 / 其余代码）：
  1. 实词反查：8 份考卷（既有 7 目录 + 形状卷 v3）的实体清单里，任一实体出现在新增行 → 命中；
  2. 形状审计：年份值、常见指标词、被禁指代词（这家公司/该企业/该厂商/该公司）→ 命中。
     年份按出现位置分列：代码与提示词正文里的年份算违规，#注释和文档字符串里的只列出来逐条解释；
  3. 清单：列出产品代码新增的全部字符串字面量（含提示词正文整段），供人工过目词表。

脚本读考卷与代码；输出只含命中项与产品代码里的字面量，不输出题面。
测试夹具（自造样例）另作知情报告：夹具词与考卷实体撞词时列出来。
返回码：产品代码有实体命中、代码/提示词里的年份、指标词或指代词 → 1。
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from p138_c_check_entities import EXISTING, load_entities  # noqa: E402

VOLUMES = EXISTING + ["outputs/评测资产/工作记忆/形状卷/v3/frozen"]
PRODUCT_PATHS = ["gpt_researcher"]
TEST_PATHS = [
    "tests/memory/test_working_memory_answer_coverage.py",
    "tests/memory/test_plan69_scorer.py",
    "tests/memory/test_plan69_tooling.py",
]

YEAR_RE = re.compile(r"(?<![\d.])(?:19|20)\d{2}(?![\d.])")
METRIC_WORDS = [
    "营收", "营业收入", "净利润", "利润率", "毛利率", "净利率", "配额", "兆瓦", "吉瓦",
    "研发投入", "研发费用", "员工人数", "产能", "出货量", "销售额", "市场份额", "市占率",
    "资产负债率", "现金流", "分红", "千吨", "万吨",
]
BANNED_PRONOUNS = ["这家公司", "该企业", "该厂商", "该公司"]
STRING_RE = re.compile(r"\"([^\"\\\n]*)\"|'([^'\\\n]*)'")
DOC_OWNERS = (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text or "").lower()


def added_lines(paths: list[str], rev_range: str | None) -> list[dict]:
    """取新增行：默认工作区（含已暂存、未跟踪）相对 HEAD；给了 rev_range 则取该段提交。"""
    base = ["git", "-C", str(ROOT), "diff", "--unified=0"]
    cmd = base + [rev_range, "--", *paths] if rev_range else base + ["HEAD", "--", *paths]
    out = subprocess.run(
        cmd, capture_output=True, encoding="utf-8", errors="replace", check=True
    ).stdout
    rows: list[dict] = []
    current, lineno = "", 0
    for line in out.splitlines():
        if line.startswith("+++ "):
            current = line[4:].split("\t")[0].strip()
            if current.startswith("b/"):  # git 的 b/ 前缀不是路径的一部分
                current = current[2:]
        elif line.startswith("@@"):
            m = re.search(r"\+(\d+)", line)
            lineno = int(m.group(1)) - 1 if m else lineno
        elif line.startswith("+"):
            lineno += 1
            rows.append({"file": current.replace("\\", "/"), "line": lineno, "text": line[1:]})
    if not rev_range:  # 未跟踪的新文件整份算新增
        untracked = subprocess.run(
            ["git", "-C", str(ROOT), "ls-files", "--others", "--exclude-standard", "--", *paths],
            capture_output=True, encoding="utf-8", errors="replace", check=True,
        ).stdout.split("\n")
        for rel in filter(None, untracked):
            for n, text in enumerate((ROOT / rel).read_text(encoding="utf-8").splitlines(), start=1):
                rows.append({"file": rel.replace("\\", "/"), "line": n, "text": text})
    return rows


def line_kinds(rel: str) -> dict[int, str]:
    """用语法解析标出文件每一行的性质：#注释 / 文档字符串 / 多行字符串正文（提示词等）。"""
    source = (ROOT / rel).read_text(encoding="utf-8")
    tree = ast.parse(source)
    doc_lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, DOC_OWNERS) and node.body:
            first = node.body[0]
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                doc_lines.update(range(first.lineno, first.end_lineno + 1))
    text_lines: set[int] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.end_lineno > node.lineno
        ):
            text_lines.update(range(node.lineno, node.end_lineno + 1))
    kinds: dict[int, str] = {}
    for n, raw in enumerate(source.splitlines(), start=1):
        stripped = raw.strip()
        if n in doc_lines:
            kinds[n] = "文档字符串"
        elif n in text_lines:
            kinds[n] = "字符串正文"
        elif stripped.startswith("#"):
            kinds[n] = "#注释"
        else:
            kinds[n] = "代码"
    return kinds


def audit(rows: list[dict], entities_by_volume: dict[str, set[str]]) -> dict:
    kinds_by_file: dict[str, dict[int, str]] = {}
    entity_hits, year_hits, metric_hits, pronoun_hits, literals = [], [], [], [], []
    for row in rows:
        file = row["file"]
        if file not in kinds_by_file:
            kinds_by_file[file] = line_kinds(file)
        kind = kinds_by_file[file].get(row["line"], "代码")
        text = row["text"]
        flat = _norm(text)
        for vol, ents in entities_by_volume.items():
            for ent in ents:
                key = _norm(ent)
                if len(key) >= 2 and key in flat:
                    entity_hits.append({**row, "volume": vol, "entity": ent, "kind": kind})
        years = YEAR_RE.findall(text)
        if years:
            year_hits.append({**row, "years": years, "kind": kind})
        for w in METRIC_WORDS:
            if w in text:
                metric_hits.append({**row, "word": w, "kind": kind})
        for w in BANNED_PRONOUNS:
            if w in text:
                pronoun_hits.append({**row, "word": w, "kind": kind})
        if kind == "字符串正文":
            if text.strip().strip("\"'"):
                literals.append({"file": file, "line": row["line"], "literal": text.strip(), "kind": kind})
        elif kind == "代码":
            for m in STRING_RE.finditer(text):
                value = next((g for g in m.groups() if g is not None), "")
                if len(value.strip()) >= 2:
                    literals.append({"file": file, "line": row["line"], "literal": value, "kind": "字符串"})
    return {
        "entity_hits": entity_hits, "year_hits": year_hits, "metric_hits": metric_hits,
        "pronoun_hits": pronoun_hits, "string_literals": literals,
    }


def _count_hits(a: dict) -> dict:
    bad_years = [h for h in a["year_hits"] if h["kind"] in ("代码", "字符串正文")]
    explained_years = [h for h in a["year_hits"] if h["kind"] in ("#注释", "文档字符串")]
    return {
        "实体": len(a["entity_hits"]),
        "年份（代码或提示词正文，违规）": len(bad_years),
        "年份（注释或文档字符串，需解释）": len(explained_years),
        "指标词": len(a["metric_hits"]),
        "指代词": len(a["pronoun_hits"]),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--range", default=None, help="如 abc1234..HEAD；默认审工作区相对 HEAD 的改动")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    entities_by_volume = {vol: load_entities(ROOT / vol) for vol in VOLUMES}
    product_rows = added_lines(PRODUCT_PATHS, args.range)
    product = audit(product_rows, entities_by_volume)
    test_rows = added_lines(TEST_PATHS, args.range)
    tests = audit(test_rows, entities_by_volume)

    result = {
        "range": args.range or "工作区相对 HEAD",
        "volumes": {vol: len(ents) for vol, ents in entities_by_volume.items()},
        "product": {"added_lines": len(product_rows), **product, "hit_counts": _count_hits(product)},
        "tests": {"added_lines": len(test_rows), **tests, "hit_counts": _count_hits(tests)},
    }
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")

    print(json.dumps({
        "range": result["range"],
        "各卷实体数": result["volumes"],
        "产品代码": {"新增行": len(product_rows), "命中": result["product"]["hit_counts"]},
        "测试夹具": {"新增行": len(test_rows), "命中": result["tests"]["hit_counts"]},
    }, ensure_ascii=False, indent=1))
    for section, name in ((product, "产品代码"), (tests, "测试夹具")):
        for key in ("entity_hits", "year_hits", "metric_hits", "pronoun_hits"):
            for h in section[key]:
                detail = h.get("entity") or h.get("word") or str(h.get("years"))
                print(f"  [{name}] {key} {detail} @ {h['file']}:{h['line']}（{h['kind']}）")

    counts = result["product"]["hit_counts"]
    failed = (
        counts["实体"] or counts["指标词"] or counts["指代词"]
        or counts["年份（代码或提示词正文，违规）"]
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
