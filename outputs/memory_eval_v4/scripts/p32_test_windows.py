# -*- coding: utf-8 -*-
"""测试：在来源页里按目标词取 ±300 字窗口，看看目标事实是否在窗口里。"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
WORK = ROOT / "outputs/memory_eval_v4/frozen/work"
graph = json.loads((WORK / "source_graph.json").read_text(encoding="utf-8"))

cases = {
    "b9400a90": {"terms": ["pegRNA", "PEmax", "spegRNA", "PE4/PE5"], "must": ["spegRNA", "PEmax", ">80", "59"]},
    "5af13502": {"terms": ["国内政治", "政治", "两党"], "must": ["国内政治", "两党", "极化"]},
    "f3b4dbaf": {"terms": ["光热"], "must": ["202", "182", "3.5"]},
}
out = []
for mid, cfg in cases.items():
    print("=====", mid)
    for c in graph["candidates"][mid]:
        p = c.get("path")
        if not p:
            continue
        fp = ROOT / p.replace(chr(92), "/")
        if not fp.exists():
            continue
        text = fp.read_text(encoding="utf-8", errors="ignore")
        for term in cfg["terms"]:
            for m in re.finditer(re.escape(term), text):
                a, b = max(0, m.start() - 300), min(len(text), m.end() + 300)
                w = text[a:b].replace("\n", " ")
                if any(k in w for k in cfg["must"]):
                    out.append({"mid": mid, "source": c["source_memory_id"], "url": c["url"],
                                "term": term, "window": w})
                    print("  HIT", term, "|", c["source_memory_id"], "len", len(w))
                    break
            else:
                continue
            break
Path(ROOT / "outputs/memory_eval_v4/dev/p32_window_test.json").write_text(
    json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print("hits:", len(out))
