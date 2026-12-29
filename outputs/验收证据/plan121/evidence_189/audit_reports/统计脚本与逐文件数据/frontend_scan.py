# -*- coding: utf-8 -*-
"""前端注释粗估：统计 frontend/ 下 .ts/.tsx（另列 .js/.jsx）文件数与 // 注释行数。
行级正则 + 块注释状态机，不去识别字符串里的 //，属粗估。只读。"""
import os
import re
import sys

ROOT = sys.argv[1]
CJK = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")
EXCL = {"node_modules", ".next", "dist", "build", "out", ".git", "__pycache__", "coverage"}


def scan(base):
    res = {}
    for dp, dn, fn in os.walk(base):
        dn[:] = [d for d in dn if d not in EXCL]
        for f in fn:
            ext = os.path.splitext(f)[1].lower()
            if ext not in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".css", ".html", ".vue"):
                continue
            p = os.path.join(dp, f)
            try:
                with open(p, encoding="utf-8", errors="replace") as fh:
                    lines = fh.read().split("\n")
            except Exception:
                continue
            r = res.setdefault(ext, {"files": 0, "lines": 0, "line_comments": 0, "block_lines": 0,
                                     "cjk_line_comments": 0, "blank": 0})
            r["files"] += 1
            r["lines"] += len(lines)
            in_block = False
            for ln in lines:
                s = ln.strip()
                if not s:
                    r["blank"] += 1
                    continue
                if ext in (".css",):
                    if s.startswith("/*") or in_block:
                        r["block_lines"] += 1
                        in_block = "*/" not in s
                    continue
                if s.startswith("//") and not in_block:
                    r["line_comments"] += 1
                    if CJK.search(s):
                        r["cjk_line_comments"] += 1
                    continue
                if in_block:
                    r["block_lines"] += 1
                    if "*/" in s:
                        in_block = False
                    continue
                if s.startswith("/*"):
                    r["block_lines"] += 1
                    if "*/" not in s:
                        in_block = True
    return res


for sub in sys.argv[2:]:
    base = os.path.join(ROOT, sub)
    print(f"== {sub} ==")
    if not os.path.isdir(base):
        print("  (不存在)")
        continue
    for ext, r in sorted(scan(base).items()):
        nonblank = r["lines"] - r["blank"]
        print(f"  {ext}: 文件 {r['files']}，总行 {r['lines']}，非空行 {nonblank}，"
              f"// 注释行 {r['line_comments']}（含中文 {r['cjk_line_comments']}），"
              f"块注释行(粗估) {r['block_lines']}，"
              f"注释行占非空行 {100.0 * (r['line_comments'] + r['block_lines']) / nonblank if nonblank else 0:.1f}%")
