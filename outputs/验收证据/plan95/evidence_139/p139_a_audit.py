# -*- coding: utf-8 -*-
"""plan/95 提交前形状/实词审计：覆盖产品代码、测试与前端（本轮改 gpt_researcher）。"""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
AUDIT_SCRIPT = ROOT / "outputs" / "memory_eval_v4" / "scripts" / "p139_a_audit_product_diff.py"
spec = importlib.util.spec_from_file_location("p139_audit", AUDIT_SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
mod.PRODUCT_PATHS = ["gpt_researcher"]
mod.TEST_PATHS = ["tests/memory/test_working_memory_semantic_reuse.py"]
entities = {vol: mod.load_entities(ROOT / vol) for vol in mod.VOLUMES}
product_rows = mod.added_lines(mod.PRODUCT_PATHS, None)
product = mod.audit(product_rows, entities)
test_rows = mod.added_lines(mod.TEST_PATHS, None)
tests = mod.audit(test_rows, entities)
result = {
    "range": "工作区相对 HEAD",
    "volumes": {vol: len(ents) for vol, ents in entities.items()},
    "product": {"added_lines": len(product_rows), **product, "hit_counts": mod._count_hits(product)},
    "tests": {"added_lines": len(test_rows), **tests, "hit_counts": mod._count_hits(tests)},
}
(ROOT / "outputs" / "plan95" / "evidence_139" / "audit_product_diff.json").write_text(
    json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
)
print(json.dumps({
    "产品代码": {"新增行": len(product_rows), "命中": result["product"]["hit_counts"]},
    "测试": {"新增行": len(test_rows), "命中": result["tests"]["hit_counts"]},
}, ensure_ascii=False, indent=1))
bad = (
    result["product"]["hit_counts"]["实体"]
    + result["product"]["hit_counts"]["年份（代码或提示词正文，违规）"]
    + result["product"]["hit_counts"]["指标词"]
    + result["product"]["hit_counts"]["指代词"]
)
raise SystemExit(1 if bad else 0)
