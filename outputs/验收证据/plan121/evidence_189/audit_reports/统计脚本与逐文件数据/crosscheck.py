# -*- coding: utf-8 -*-
"""独立口径交叉核对：用正则数纯 # 注释行、用 ast.get_docstring 数 docstring，
与主脚本（tokenize 口径）逐文件比对。只读。"""
import ast
import io
import json
import os
import re
import sys
import tokenize

ROOT = sys.argv[1]
OUT_DIR = sys.argv[2]
recs = json.load(open(os.path.join(OUT_DIR, "per_file.json"), encoding="utf-8"))

PURE = re.compile(r"^\s*#")
tot = {"pure_rx": 0, "pure_tok": 0, "funcs_rx": 0, "funcs_tok": 0, "fdoc_rx": 0, "fdoc_tok": 0,
       "mdoc_rx": 0, "mdoc_tok": 0, "lines": 0, "mismatch_pure": 0, "mismatch_fdoc": 0}
worst = []
for r in recs:
    p = os.path.join(ROOT, r["path"])
    if not os.path.isfile(p):
        continue
    with tokenize.open(p) as fh:
        src = fh.read()
    lines = src.splitlines()
    tot["lines"] += len(lines)
    pure_rx = sum(1 for l in lines if PURE.match(l))
    tree = ast.parse(src)
    funcs = fdocs = 0
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs += 1
            if ast.get_docstring(node) is not None:
                fdocs += 1
    mdoc = 1 if ast.get_docstring(tree) is not None else 0
    tot["pure_rx"] += pure_rx
    tot["pure_tok"] += r["pure"]
    tot["funcs_rx"] += funcs
    tot["funcs_tok"] += r["funcs"]
    tot["fdoc_rx"] += fdocs
    tot["fdoc_tok"] += r["funcs_doc"]
    tot["mdoc_rx"] += mdoc
    tot["mdoc_tok"] += r["has_mod_doc"]
    if pure_rx != r["pure"]:
        tot["mismatch_pure"] += 1
        worst.append((r["path"], pure_rx, r["pure"]))
    if fdocs != r["funcs_doc"] or funcs != r["funcs"]:
        tot["mismatch_fdoc"] += 1
        print("FUNC MISMATCH", r["path"], funcs, r["funcs"], fdocs, r["funcs_doc"])
print(json.dumps(tot, ensure_ascii=False))
print("纯注释行口径不一致的文件（前 10，正则数 / tokenize 数）：")
for w in worst[:10]:
    print("  ", w)

# 文件总行数口径：splitlines 与主脚本
print("主脚本总行数合计：", sum(r["total_lines"] for r in recs))
