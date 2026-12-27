#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""注释同步自动检查（规则：方案/知识库/08-代码文件放置与命名规则.md §5.1）。

三类违规（存量走基线豁免，只拦新增与改动）：
1. 数字不一致：与常量紧邻的注释、或注释里点名的常量，其默认值/门槛/阈值/超时数字与代码现行值不一致；
2. 编号引用悬空：注释/文档字符串里的 plan/计划/报告/契约/evidence 编号或已删除目录路径
   在当前仓库找不到现行文件/证据目录；
3. 改代码没同改注释：相对 --base 的改动里，某个原本带注释或文档字符串的函数/常量代码改了，
   但它对应的注释/文档字符串没有同步改。

用法：
  python scripts/check_comment_sync.py                 # 只跑静态检查（检查 1、2，存量豁免）
  python scripts/check_comment_sync.py --base <提交>   # 追加检查 3（代码改动 vs 注释同步）
  python scripts/check_comment_sync.py --write-baseline  # 重新生成存量豁免基线
退出码：0 通过；1 有违规。
"""
from __future__ import annotations

import ast
import hashlib
import io
import json
import re
import subprocess
import sys
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASELINE = Path(__file__).resolve().parent / "comment_sync_baseline.json"
SCAN_ROOTS = ("gpt_researcher", "backend", "multi_agents", "deep_agents", "scripts", "reranker", "tests")
SKIP_PARTS = ("legacy", "__pycache__")

NUM_RE = r"-?\d+(?:\.\d+)?"
R_DEFAULT = re.compile(r"默认(?:值|阈值|开关)?\s*(?:为|是|设为|保持|[:：=])?\s*(" + NUM_RE + r")")
R_THRESHOLD = re.compile(r"(?:门槛|阈值)(?:下限|上限)?\s*(?:为|是|[:：=])?\s*(" + NUM_RE + r")")
R_TIMEOUT = re.compile(r"(?:超时|时限)(?:上限|下限)?\s*(?:为|是|[:：=])?\s*(" + NUM_RE + r")\s*秒")
R_NAME_VALUE = re.compile(r"\b([A-Z][A-Z0-9_]{2,})\s*(?:=|==|为|是)\s*(-?\d+(?:\.\d+)?|\"[^\"]*\"|[Tt]rue|[Ff]alse)\b")
R_PLAN = re.compile(r"(?:plan\s*/?\s*|计划\s*)(\d+)")
R_REPORT = re.compile(r"报告\s*(\d+)")
R_CONTRACT = re.compile(r"契约\s*([CD]?\d+)")
R_EVIDENCE = re.compile(r"\bevidence_(\d+)")
R_DEAD_DIR = re.compile(r"(?:量化评测/|方案/Plan|方案/评测指标数据)")


def git(args: list[str]) -> str:
    return subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=ROOT, capture_output=True,
                          text=True, encoding="utf-8").stdout


def current_files() -> list[str]:
    tracked = git(["ls-files", "*.py"]).splitlines()
    untracked = git(["ls-files", "--others", "--exclude-standard", "*.py"]).splitlines()
    out = []
    for f in sorted(set(tracked) | set(untracked)):
        if any(part in SKIP_PARTS for part in f.split("/")):
            continue
        if f.startswith(SCAN_ROOTS) or f in {"main.py", "cli.py"}:
            out.append(f)
    return out


def parse_file(text: str):
    tree = ast.parse(text)
    lines = text.splitlines(keepends=True)
    return tree, lines


def constants_in(tree: ast.AST) -> dict[str, dict]:
    """收集模块级/类级简单字面量常量：name -> {value, lineno, kind}。"""
    result: dict[str, dict] = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if len(targets) != 1 or not isinstance(targets[0], ast.Name):
            continue
        value_node = node.value
        if value_node is None:
            continue
        try:
            value = ast.literal_eval(value_node)
        except Exception:
            continue
        if not isinstance(value, (int, float, str, bool)) or value is None:
            continue
        result[targets[0].id] = {"value": value, "lineno": node.lineno,
                                 "kind": "bool" if isinstance(value, bool) else
                                         "num" if isinstance(value, (int, float)) else "str"}
    return result


def comment_items(text: str) -> list[dict]:
    """提取注释与文档字符串，返回 [{lineno, kind, text}]。"""
    items = []
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                items.append({"lineno": first.lineno, "end": first.end_lineno or first.lineno,
                              "kind": "doc", "text": first.value.value,
                              "owner": getattr(node, "name", "<module>")})
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == tokenize.COMMENT:
            items.append({"lineno": tok.start[0], "end": tok.start[0], "kind": "comment",
                          "text": tok.string, "owner": None})
    return items


def attached_comments(text: str, const_lineno: int) -> list[str]:
    """取紧贴常量赋值上方的连续 # 注释块 + 同行尾注释。"""
    lines = text.splitlines()
    idx = const_lineno - 1
    out = []
    # 同行尾注释
    line = lines[idx] if idx < len(lines) else ""
    m = re.search(r"#.*$", line)
    if m:
        out.append(m.group(0))
    # 上方连续注释块（允许中间没有空行）
    j = idx - 1
    block = []
    while j >= 0 and lines[j].strip().startswith("#"):
        block.append(lines[j].strip())
        j -= 1
    if block:
        out.extend(reversed(block))
    return out


def norm_fp(file: str, rule: str, text: str) -> str:
    payload = f"{file}|{rule}|{' '.join(text.split())}"
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


class Index:
    """当前仓库可定位编号索引。"""

    def __init__(self, root: Path):
        self.root = root
        self.docs = ""
        for base in [root / "方案", root / "AGENTS.md"]:
            if base.is_file():
                self.docs += base.read_text(encoding="utf-8") + "\n"
            elif base.is_dir():
                for p in base.rglob("*.md"):
                    self.docs += p.read_text(encoding="utf-8", errors="ignore") + "\n"
        self.evidence_dirs = {p.name for p in root.glob("outputs/**/evidence_*") if p.is_dir()}

    def plan_present(self, num: str) -> bool:
        if re.search(r"(?:plan\s*/?\s*|计划\s*)" + re.escape(num) + r"(?!\d)", self.docs):
            return True
        for folder in ("方案/智能体循环与工具调用层重构", "方案/知识库", "方案"):
            d = self.root / folder
            if d.is_dir():
                for p in d.rglob(f"{num}-*.md"):
                    return True
                for p in d.rglob(f"*{num}*"):
                    if p.is_file() and num in p.name:
                        return True
        return False

    def token_present(self, pattern: str, num: str) -> bool:
        return re.search(pattern, self.docs) is not None

    def evidence_present(self, num: str) -> bool:
        return f"evidence_{num}" in self.evidence_dirs


def check_static(file: str, text: str, index: Index) -> list[dict]:
    violations = []
    try:
        tree, _ = parse_file(text)
    except (SyntaxError, UnicodeDecodeError):
        return [{"file": file, "line": 0, "rule": "parse_error", "message": "文件无法解析"}]
    constants = constants_in(tree)
    items = comment_items(text)

    # ---- 检查 1：数字不一致
    # 紧邻常量（上方连续注释块/同行尾注释）的注释里写了“默认/门槛/阈值/超时 N”时，
    # 按常量名语义归属到该常量并核对现行值；含历史变化叙述的注释行跳过。
    num_consts = sorted(((meta["lineno"], name, meta) for name, meta in constants.items()
                         if meta["kind"] == "num"), key=lambda x: x[0])
    historical_marks = ("→", "曾", "时代", "原来", "此前", "旧", "以前", "从 ", "改为", "调到", "降到", "升到")
    for item in items:
        if item["kind"] != "comment":
            continue
        if any(mark in item["text"] for mark in historical_marks):
            continue
        for pat, kind in ((R_DEFAULT, "默认"), (R_THRESHOLD, "门槛"), (R_TIMEOUT, "超时")):
            for m in pat.finditer(item["text"]):
                try:
                    num = float(m.group(1))
                except ValueError:
                    continue
                tail = item["text"][m.end():m.end() + 2]
                if tail[:1] in ("%", "-", "–", "~", "倍"):
                    continue
                near = [c for c in num_consts if 0 < c[0] - item["lineno"] <= 6]
                if not near:
                    continue
                picked = None
                if kind == "超时":
                    picked = next((c for c in near if "TIMEOUT" in c[1] or "DEADLINE" in c[1]), None)
                elif kind == "门槛":
                    picked = next((c for c in near if any(k in c[1] for k in ("SCORE", "THRESHOLD", "MIN", "MAX"))), None)
                if picked is None:
                    picked = near[0]
                name = picked[1]
                meta = picked[2]
                # 只在注释紧邻该常量（上方连续注释块/同行尾注释）时算
                if not any(item["text"].strip() in c for c in attached_comments(text, meta["lineno"])):
                    continue
                if abs(num - float(meta["value"])) > 1e-9:
                    violations.append({
                        "file": file, "line": meta["lineno"], "rule": "number_mismatch",
                        "message": f"注释写{kind} {m.group(1)}，常量 {name}={meta['value']}",
                        "text": item["text"],
                    })
    # 注释/文档字符串点名常量 = 值
    for item in items:
        for m in R_NAME_VALUE.finditer(item["text"]):
            name, raw = m.group(1), m.group(2)
            if name not in constants:
                continue
            meta = constants[name]
            try:
                written = ast.literal_eval(raw)
            except Exception:
                continue
            if meta["kind"] == "bool":
                if str(written).lower() != str(meta["value"]).lower():
                    violations.append({"file": file, "line": item["lineno"], "rule": "number_mismatch",
                                       "message": f"注释写 {name}={raw}，代码为 {meta['value']}",
                                       "text": item["text"][:200]})
            elif meta["kind"] == "num":
                try:
                    if abs(float(written) - float(meta["value"])) > 1e-9:
                        violations.append({"file": file, "line": item["lineno"], "rule": "number_mismatch",
                                           "message": f"注释写 {name}={raw}，代码为 {meta['value']}",
                                           "text": item["text"][:200]})
                except (TypeError, ValueError):
                    pass
            elif meta["kind"] == "str":
                if str(written) != str(meta["value"]):
                    violations.append({"file": file, "line": item["lineno"], "rule": "number_mismatch",
                                       "message": f"注释写 {name}={raw}，代码为 {meta['value']!r}",
                                       "text": item["text"][:200]})

    # ---- 检查 2：编号引用悬空
    for item in items:
        text_item = item["text"]
        if R_DEAD_DIR.search(text_item):
            violations.append({"file": file, "line": item["lineno"], "rule": "dangling_ref",
                               "message": f"引用了已删除目录：{R_DEAD_DIR.search(text_item).group(0)}",
                               "text": text_item[:200]})
        for m in R_PLAN.finditer(text_item):
            if not index.plan_present(m.group(1)):
                violations.append({"file": file, "line": item["lineno"], "rule": "dangling_ref",
                                   "message": f"plan/计划 {m.group(1)} 在当前仓库找不到现行文件",
                                   "text": text_item[:200]})
        for m in R_REPORT.finditer(text_item):
            if not index.token_present(r"报告\s*" + re.escape(m.group(1)) + r"(?!\d)", m.group(1)):
                violations.append({"file": file, "line": item["lineno"], "rule": "dangling_ref",
                                   "message": f"报告 {m.group(1)} 在当前仓库找不到现行记录",
                                   "text": text_item[:200]})
        for m in R_CONTRACT.finditer(text_item):
            if not index.token_present(r"契约\s*" + re.escape(m.group(1)) + r"(?!\w)", m.group(1)):
                violations.append({"file": file, "line": item["lineno"], "rule": "dangling_ref",
                                   "message": f"契约 {m.group(1)} 在当前仓库找不到现行定义",
                                   "text": text_item[:200]})
        for m in R_EVIDENCE.finditer(text_item):
            if not index.evidence_present(m.group(1)):
                violations.append({"file": file, "line": item["lineno"], "rule": "dangling_ref",
                                   "message": f"evidence_{m.group(1)} 证据目录不存在",
                                   "text": text_item[:200]})
    return violations


def check_diff(base: str, index: Index) -> list[dict]:
    """检查 3：相对 base 改动中，原本有注释/文档字符串的函数/常量代码变了但注释没同步。"""
    violations = []
    changed = [f for f in git(["diff", "--name-only", base, "--", "*.py"]).splitlines() if f]
    for file in changed:
        if any(part in SKIP_PARTS for part in file.split("/")):
            continue
        old_text = git(["show", f"{base}:{file}"])
        try:
            new_text = (ROOT / file).read_text(encoding="utf-8")
        except FileNotFoundError:
            continue
        try:
            old_tree, old_lines = parse_file(old_text)
            new_tree, new_lines = parse_file(new_text)
        except (SyntaxError, UnicodeDecodeError):
            continue
        old_funcs = _func_map(old_tree, old_lines)
        new_funcs = _func_map(new_tree, new_lines)
        old_comments = "" if old_text == new_text else old_text
        for qual, old_func in old_funcs.items():
            if qual not in new_funcs:
                continue
            new_func = new_funcs[qual]
            if old_func["code"] == new_func["code"]:
                continue  # 代码没变
            if not old_func["doc"] and not old_func["attached"]:
                continue  # 原本就没写注释：不强制
            if old_func["doc"] == new_func["doc"] and old_func["attached"] == new_func["attached"]:
                violations.append({"file": file, "line": new_func["lineno"], "rule": "code_changed_comment_stale",
                                   "message": f"函数 {qual} 代码改了（{old_func['code_sha'][:8]}→{new_func['code_sha'][:8]}），注释/文档字符串未同步"})
        # 常量值变化且紧邻注释未改
        old_consts = constants_in(old_tree)
        new_consts = constants_in(new_tree)
        for name, old_meta in old_consts.items():
            if name not in new_consts:
                continue
            new_meta = new_consts[name]
            if old_meta["value"] == new_meta["value"]:
                continue
            old_att = "\n".join(attached_comments(old_text, old_meta["lineno"]))
            new_att = "\n".join(attached_comments(new_text, new_meta["lineno"]))
            if old_att == new_att:
                violations.append({"file": file, "line": new_meta["lineno"], "rule": "code_changed_comment_stale",
                                   "message": f"常量 {name} 值 {old_meta['value']!r}→{new_meta['value']!r}，紧邻注释未同步"})
    return violations


def _strip_docstrings(tree: ast.AST) -> ast.AST:
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)                     and isinstance(first.value.value, str):
                node.body = node.body[1:] or [ast.Pass()]
    return tree


def _func_map(tree: ast.AST, lines: list[str]) -> dict[str, dict]:
    """按“类.方法 / 外层函数.内层函数”限定名建索引，避免不同类同名方法互相覆盖。"""
    out: dict[str, dict] = {}

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qual = prefix + child.name
                doc = ast.get_docstring(child) or ""
                # 代码哈希先去掉文档字符串：只改注释/文档字符串不算“代码改了”
                import copy as _copy
                binary = ast.dump(_strip_docstrings(_copy.deepcopy(child)),
                                  include_attributes=False, annotate_fields=True)
                sha = hashlib.sha1(binary.encode("utf-8")).hexdigest()
                start = child.lineno
                attached = []
                j = start - 2
                while j >= 0 and lines[j].strip().startswith("#"):
                    attached.append(lines[j].strip())
                    j -= 1
                out[qual] = {"doc": doc, "attached": "\n".join(reversed(attached)),
                             "code_sha": sha, "lineno": start, "code": binary}
                visit(child, qual + ".")
            elif isinstance(child, ast.ClassDef):
                visit(child, prefix + child.name + ".")
            else:
                visit(child, prefix)

    visit(tree, "")
    return out


def main() -> int:
    argv = sys.argv[1:]
    base = None
    write_baseline = "--write-baseline" in argv
    if "--base" in argv:
        base = argv[argv.index("--base") + 1]

    index = Index(ROOT)
    files = current_files()
    static_violations: list[dict] = []
    for file in files:
        try:
            text = (ROOT / file).read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError):
            continue
        static_violations.extend(check_static(file, text, index))

    # 指纹→违规，便于基线豁免
    def fp_of(v: dict) -> str:
        return norm_fp(v["file"], v["rule"], str(v.get("text") or v.get("message") or ""))

    current = {fp_of(v): v for v in static_violations}
    if write_baseline:
        data = {"description": "注释同步检查存量豁免基线（只豁免静态检查 1/2；新增与改动仍受检）",
                "count": len(current), "entries": sorted(current)}
        BASELINE.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"COMMENT_SYNC_BASELINE_WRITTEN count={len(current)}")
        return 0

    baseline = set()
    if BASELINE.is_file():
        baseline = set(json.loads(BASELINE.read_text(encoding="utf-8")).get("entries", []))

    new_static = [v for fp, v in current.items() if fp not in baseline]

    diff_violations = []
    if base:
        if subprocess.run(["git", "rev-parse", "--verify", base + "^{commit}"], cwd=ROOT,
                          capture_output=True).returncode != 0:
            print(f"COMMENT_SYNC_CHECK_FAILED 基线提交不存在：{base}")
            return 1
        # 静态检查只查本次改动文件（存量豁免之外的原有文件不再重报）
        changed_files = set(git(["diff", "--name-only", base, "--", "*.py"]).splitlines())
        new_static = [v for v in new_static if v["file"] in changed_files]
        diff_violations = check_diff(base, index)

    violations = new_static + diff_violations
    if violations:
        print("COMMENT_SYNC_CHECK_FAILED")
        for v in violations:
            print(f"- [{v['rule']}] {v['file']}:{v.get('line', 0)} {v['message']}")
        print(f"共 {len(violations)} 项违规（存量豁免 {len(baseline)} 条）")
        return 1
    print(f"COMMENT_SYNC_CHECK_OK static={len(files)} files baseline={len(baseline)} diff={len(diff_violations)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
