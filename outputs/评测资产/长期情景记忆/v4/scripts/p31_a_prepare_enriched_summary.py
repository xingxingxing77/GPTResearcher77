# -*- coding: utf-8 -*-
"""准备报告 26 扩写集合的 50 条摘要清单（7 条扩写 + 43 条原样），供冻结集 v2 原集合 vs 扩写集合 A/B 使用。"""
import json
import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"

mem = json.loads((DEV / "memory_full_text.json").read_text(encoding="utf-8"))
enr = json.loads((WORK / "p26_enriched_texts.json").read_text(encoding="utf-8"))["texts"]
rows = []
for m in mem:
    mid = m["memory_id"]
    text = enr.get(mid, m["summary"])
    rows.append({"memory_id": mid, "summary": text, "enriched": mid in enr})
(WORK / "write_side_enriched_summary.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
print("n:", len(rows), "enriched:", sum(1 for r in rows if r["enriched"]))
print("ids:", [r["memory_id"] for r in rows if r["enriched"]])
