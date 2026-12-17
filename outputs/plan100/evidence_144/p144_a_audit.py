# -*- coding: utf-8 -*-
"""plan/100 提交前形状/实词审计：覆盖产品 Python 代码与测试改动。"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
AUDIT_SCRIPT = ROOT / "outputs" / "memory_eval_v4" / "scripts" / "p139_a_audit_product_diff.py"
spec = importlib.util.spec_from_file_location("p139_audit", AUDIT_SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

mod.PRODUCT_PATHS = ["gpt_researcher"]
mod.TEST_PATHS = ["tests/memory/test_working_memory_session_reuse.py"]

entities_by_volume = {vol: mod.load_entities(ROOT / vol) for vol in mod.VOLUMES}
product_rows = mod.added_lines(mod.PRODUCT_PATHS, None)
product = mod.audit(product_rows, entities_by_volume)
test_rows = mod.added_lines(mod.TEST_PATHS, None)
tests = mod.audit(test_rows, entities_by_volume)

result = {
    "range": "工作区相对 HEAD",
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
}
out = HERE / "audit_product_diff.json"
out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps({
    "产品代码": {"新增行": len(product_rows), "命中": result["product"]["hit_counts"]},
    "测试": {"新增行": len(test_rows), "命中": result["tests"]["hit_counts"]},
}, ensure_ascii=False, indent=1))
bad = (
    result["product"]["hit_counts"]["实体"]
    + result["product"]["hit_counts"]["年份（代码或提示词正文，违规）"]
    + result["product"]["hit_counts"]["指标词"]
    + result["product"]["hit_counts"]["指代词"]
    + result["tests"]["hit_counts"]["实体"]
    + result["tests"]["hit_counts"]["年份（代码或提示词正文，违规）"]
    + result["tests"]["hit_counts"]["指标词"]
    + result["tests"]["hit_counts"]["指代词"]
)
raise SystemExit(1 if bad else 0)
