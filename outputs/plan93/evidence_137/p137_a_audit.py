# -*- coding: utf-8 -*-
"""plan/93 提交前形状/实词审计：覆盖产品 Python 代码、测试与前端改动。"""
from __future__ import annotations

import importlib.util
import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RANGE = os.environ.get("PLAN93_AUDIT_RANGE", "d332ad5..HEAD")
AUDIT_SCRIPT = ROOT / "outputs" / "memory_eval_v4" / "scripts" / "p139_a_audit_product_diff.py"
spec = importlib.util.spec_from_file_location("p139_audit", AUDIT_SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

mod.PRODUCT_PATHS = [
    "gpt_researcher",
    "backend/chat/chat.py",
    "backend/server/app.py",
    "backend/server/server_utils.py",
    "backend/server/websocket_manager.py",
    "backend/server/task_memory_store.py",
]
mod.TEST_PATHS = ["tests/memory/test_working_memory_task_memory.py"]

entities_by_volume = {vol: mod.load_entities(ROOT / vol) for vol in mod.VOLUMES}
product_rows = mod.added_lines(mod.PRODUCT_PATHS, RANGE)
product = mod.audit(product_rows, entities_by_volume)
test_rows = mod.added_lines(mod.TEST_PATHS, RANGE)
tests = mod.audit(test_rows, entities_by_volume)

frontend_paths = [
    "frontend/nextjs/app/page.tsx",
    "frontend/nextjs/app/research/[id]/page.tsx",
    "frontend/nextjs/hooks/ResearchHistoryContext.tsx",
    "frontend/nextjs/hooks/useResearchHistory.ts",
    "frontend/nextjs/hooks/useWebSocket.ts",
]
frontend_rows = mod.added_lines(frontend_paths, RANGE)
frontend_hits = {"entity_hits": [], "year_hits": [], "metric_hits": [], "pronoun_hits": []}
for row in frontend_rows:
    text = row["text"]
    flat = re.sub(r"\s+", "", text).lower()
    for vol, ents in entities_by_volume.items():
        for ent in ents:
            key = re.sub(r"\s+", "", ent or "").lower()
            if len(key) >= 2 and key in flat:
                frontend_hits["entity_hits"].append({**row, "volume": vol, "entity": ent})
    for year in re.findall(r"(?<![\d.])(?:19|20)\d{2}(?![\d.])", text):
        frontend_hits["year_hits"].append({**row, "years": [year]})
    for word in mod.METRIC_WORDS:
        if word in text:
            frontend_hits["metric_hits"].append({**row, "word": word})
    for word in mod.BANNED_PRONOUNS:
        if word in text:
            frontend_hits["pronoun_hits"].append({**row, "word": word})

result = {
    "range": RANGE,
    "volumes": {vol: len(ents) for vol, ents in entities_by_volume.items()},
    "product": {
        "added_lines": len(product_rows),
        **product,
        "hit_counts": mod._count_hits(product),
    },
    "tests": {
        "added_lines": len(test_rows),
        **tests,
        "hit_counts": mod._count_hits(tests),
    },
    "frontend": {
        "added_lines": len(frontend_rows),
        **frontend_hits,
        "hit_counts": {
            "实体": len(frontend_hits["entity_hits"]),
            "年份": len(frontend_hits["year_hits"]),
            "指标词": len(frontend_hits["metric_hits"]),
            "指代词": len(frontend_hits["pronoun_hits"]),
        },
    },
}
out = ROOT / "outputs" / "plan93" / "evidence_137" / "audit_product_diff.json"
out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps({
    "产品代码": {"新增行": len(product_rows), "命中": result["product"]["hit_counts"]},
    "测试": {"新增行": len(test_rows), "命中": result["tests"]["hit_counts"]},
    "前端": {"新增行": len(frontend_rows), "命中": result["frontend"]["hit_counts"]},
}, ensure_ascii=False, indent=1))
bad = (
    result["product"]["hit_counts"]["实体"]
    + result["product"]["hit_counts"]["年份（代码或提示词正文，违规）"]
    + result["product"]["hit_counts"]["指标词"]
    + result["product"]["hit_counts"]["指代词"]
    + sum(result["frontend"]["hit_counts"].values())
)
raise SystemExit(1 if bad else 0)
