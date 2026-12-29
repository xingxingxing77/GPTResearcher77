# -*- coding: utf-8 -*-
"""补充统计（只读）：
1) 疑似被注释掉的代码样例；2) 编号引用按子包；3) # 注释里的“变更日志式”文件；
4) 中文占比按子包；5) 连续 # 注释块数量；6) 函数上方 3 行内有 # 注释的比例。"""
import ast
import importlib.util
import io
import json
import os
import re
import sys
import tokenize
from collections import defaultdict

ROOT = sys.argv[1]
OUT_DIR = sys.argv[2]
spec = importlib.util.spec_from_file_location(
    "audit", os.path.join(OUT_DIR, "audit_comments.py"))
sys.argv = [sys.argv[0], ROOT, OUT_DIR, "main"]
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)

recs = json.load(open(os.path.join(OUT_DIR, "per_file.json"), encoding="utf-8"))
by = {r["path"]: r for r in recs}

print("## 1 疑似被注释掉的代码：严格口径样例（前 25 行）与宽口径样例（前 15 行）")
strict_samples, broad_only = [], []
for r in recs:
    if not r["comment_code_like"]:
        continue
    lines = audit.split_lines(audit.load_source(os.path.join(ROOT, r["path"]))[0])
    for i, ln in enumerate(lines, 1):
        s = ln.strip()
        if s.startswith("#") and audit.looks_like_code(ln):
            if audit.looks_like_code_strict(ln):
                strict_samples.append((r["path"], i, s[:90]))
            else:
                broad_only.append((r["path"], i, s[:90]))
print(f"严格 {len(strict_samples)} 行；宽口径多出的 {len(broad_only)} 行")
for x in strict_samples[:25]:
    print("  严格:", x)
for x in broad_only[:15]:
    print("  仅宽:", x)

print("\n## 2 编号引用命中行按 gpt_researcher 子包 / tests 子包（#注释+docstring）")
def sub(p):
    parts = p.split("/")
    return "/".join(parts[:2]) if len(parts) > 2 else parts[0]
agg = defaultdict(lambda: [0, 0, 0, 0])  # 编号引用, 日期, 纯#注释, doc行
for r in recs:
    k = sub(r["path"])
    a = agg[k]
    a[0] += r["ref_comment"] + r["ref_doc"]
    a[1] += r["feats_comment"].get("日期", 0) + r["feats_doc"].get("日期", 0)
    a[2] += r["pure"]
    a[3] += r["doc"]
for k, v in sorted(agg.items(), key=lambda kv: -kv[1][0]):
    if v[0] or v[1]:
        print(f"  {k}: 编号引用 {v[0]}，日期 {v[1]}（纯#注释 {v[2]}，docstring行 {v[3]}）")
print("  编号引用为 0 的目录数：", sum(1 for v in agg.values() if not v[0]), "/", len(agg))

print("\n## 3 # 注释/docstring 里的“变更日志式”（全文件任一注释行含日期或 plan/计划编号，≥3 处）")
cl = []
for r in recs:
    d = r["feats_comment"].get("日期", 0) + r["feats_doc"].get("日期", 0)
    p = (r["feats_comment"].get("plan/N", 0) + r["feats_doc"].get("plan/N", 0)
         + r["feats_comment"].get("计划N", 0) + r["feats_doc"].get("计划N", 0))
    if d >= 3 or p >= 3:
        cl.append((r["path"], d, p))
print(f"  共 {len(cl)} 个文件（日期≥3：{sum(1 for x in cl if x[1] >= 3)}；plan/计划编号≥3：{sum(1 for x in cl if x[2] >= 3)}）")
for x in sorted(cl, key=lambda x: -(x[1] + x[2]))[:15]:
    print(f"  {x[0]}: 日期 {x[1]}，编号 {x[2]}，合计 {x[1] + x[2]}")

print("\n## 4 中文占比按顶层包/子包（含 CJK 的注释行 / 全部注释行）")
agg2 = defaultdict(lambda: [0, 0])
for r in recs:
    k = r["path"].split("/")[0] if "/" in r["path"] else "根目录"
    agg2[k][0] += r["cjk_comment_units"] + r["cjk_doc_units"]
    agg2[k][1] += r["comment_units"] + r["doc_units"]
for k, v in sorted(agg2.items()):
    print(f"  {k}: {v[0]}/{v[1]} = {100.0 * v[0] / v[1]:.1f}%" if v[1] else f"  {k}: -")
for top in ("gpt_researcher",):
    agg3 = defaultdict(lambda: [0, 0])
    for r in recs:
        if r["path"].startswith(top + "/") and "/" in r["path"][len(top) + 1:]:
            k = top + "/" + r["path"][len(top) + 1:].split("/")[0]
            agg3[k][0] += r["cjk_comment_units"] + r["cjk_doc_units"]
            agg3[k][1] += r["comment_units"] + r["doc_units"]
        elif r["path"].startswith(top + "/"):
            agg3[top + "/(包根文件)"][0] += r["cjk_comment_units"] + r["cjk_doc_units"]
            agg3[top + "/(包根文件)"][1] += r["comment_units"] + r["doc_units"]
    print("  -- gpt_researcher 子包 --")
    for k, v in sorted(agg3.items()):
        print(f"  {k}: {v[0]}/{v[1]} = {100.0 * v[0] / v[1]:.1f}%" if v[1] else f"  {k}: -")
no_cjk = [r["path"] for r in recs if (r["comment_units"] + r["doc_units"]) and
          not (r["cjk_comment_units"] + r["cjk_doc_units"])]
print(f"  有注释但一行中文都没有的文件：{len(no_cjk)}（多为上游英文代码/测试）")

print("\n## 5 连续纯 # 注释块数量（相邻行连成一块）")
blocks = 0
blocks_ge3 = 0
for r in recs:
    if not r["pure"]:
        continue
    lines = audit.split_lines(audit.load_source(os.path.join(ROOT, r["path"]))[0])
    prev = False
    run = 0
    for ln in lines:
        # 用 tokenize 口径的纯注释判断太重，这里用正则近似（只在纯注释行内部）
        is_p = bool(re.match(r"^\s*#", ln))
        if is_p and not prev:
            blocks += 1
            run = 1
        elif is_p:
            run += 1
        else:
            if prev and run >= 3:
                blocks_ge3 += 1
            run = 0
        prev = is_p
    if prev and run >= 3:
        blocks_ge3 += 1
print(f"  纯 # 注释块（正则近似）：{blocks} 块，其中≥3 行的块 {blocks_ge3}")

print("\n## 6 函数上方 3 行内有纯 # 注释（装饰器以上算起，不跨空行以外的内容）")
tot = near3 = near1 = 0
for r in recs:
    if not r["funcs"]:
        continue
    p = os.path.join(ROOT, r["path"])
    src, _ = audit.load_source(p)
    lines = audit.split_lines(src)
    pure = set()
    try:
        for t in tokenize.generate_tokens(io.StringIO(src).readline):
            if t.type == tokenize.COMMENT:
                pure.add(t.start[0])
    except Exception:
        pass
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            tot += 1
            start = node.decorator_list[0].lineno if node.decorator_list else node.lineno
            above = [start - k for k in (1, 2, 3) if start - k >= 1]
            if any(ln in pure and lines[ln - 1].strip().startswith("#") for ln in above):
                near3 += 1
            if above and above[0] in pure and lines[above[0] - 1].strip().startswith("#"):
                near1 += 1
print(f"  函数 {tot}，上方 3 行内有 # 注释 {near3}（{100.0 * near3 / tot:.1f}%），紧邻上一行 {near1}（{100.0 * near1 / tot:.1f}%）")
