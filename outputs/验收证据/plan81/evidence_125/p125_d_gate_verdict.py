# -*- coding: utf-8 -*-
"""plan/81 方向门判定（不调用模型）。通过线写死在计划 81 第 6 节第 5 步：

  1. PE03、PE10 两题的 6 条标准小问全部对上号（至少有一条拆出的小问对应它）；
  2. 12 个任务丢弃的小问数合计为 0；
  3. 补跑后仍走备用做法的任务 0 个；
  4. 拆出的小问和补充查询里，出现原任务没有的专有名词 0 处
     （专有名词取全部存档考卷和第 6 版卷登记的实体，沿用 p125_a 的取法）。
另外核对模型身份：每次请求都是指定模型、思考强度 low，返回的模型也一致。

终端只打印题号和计数。用法：
    .venv/Scripts/python.exe p125_d_gate_verdict.py
产物：direction_gate_verdict.json。返回码：0 通过；1 不通过。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import p125_a_audit_product_diff as audit  # noqa: E402

OUT = HERE / "direction_gate"
FROZEN_V5 = ROOT / "outputs" / "wm_eval_partial_v5" / "frozen"
MODEL = "deepseek-v4.1-flash"
GATE_TASKS = ["PE03", "PE10"]


def main() -> int:
    plan_summary = json.loads((OUT / "plan_summary.json").read_text(encoding="utf-8"))
    mapping = json.loads((OUT / "mapping.json").read_text(encoding="utf-8"))
    tasks = {task["task_id"]: task for task in json.loads((FROZEN_V5 / "tasks.json").read_text(encoding="utf-8"))["tasks"]}

    expected = [f"{task_id}|{sub['subq_id']}" for task_id in GATE_TASKS for sub in tasks[task_id]["sub_questions"]]
    consensus = mapping["consensus"]
    unmapped = sorted(item for item in expected if not consensus.get(item))
    missing_verdict = sorted(item for item in expected if consensus.get(item) is None)

    entities: set[str] = set()
    for folder in audit.exam_dirs():
        entities |= audit.volume_entities(folder)
    entity_hits = []
    for task_id in plan_summary["tasks"]:
        unit = json.loads((OUT / "plan" / f"{task_id}.json").read_text(encoding="utf-8"))
        query = unit["query"]
        texts = [facet["text"] for facet in unit["facets"]] + list(unit["supplements"])
        for text in texts:
            for entity in entities:
                if len(entity) >= 2 and entity in text and entity not in query:
                    entity_hits.append({"task_id": task_id, "entity": entity})

    guard = plan_summary["guard"]
    verdict = {
        "step": "plan81_direction_gate",
        "product_commit": plan_summary["product_commit"],
        "lines": {
            "six_sub_questions_mapped": {
                "pass": not unmapped and not missing_verdict,
                "expected": len(expected),
                "mapped": len(expected) - len(unmapped) - len(missing_verdict),
                "unmapped": unmapped,
                "without_verdict": missing_verdict,
            },
            "dropped_facets_zero": {"pass": plan_summary["totals"]["dropped_facets"] == 0, "dropped": plan_summary["totals"]["dropped_facets"]},
            "fallback_after_retry_zero": {
                "pass": not plan_summary["totals"]["fallback_after_retry"],
                "tasks": plan_summary["totals"]["fallback_after_retry"],
            },
            "no_foreign_entity_in_facets": {"pass": not entity_hits, "hits": entity_hits, "entity_pool": len(entities)},
        },
        "model_identity": {
            "pass": guard["all_requests_designated_model_and_low"] and guard["all_models_match"]
            and mapping["summary"]["models_returned"] == [MODEL],
            "plan_requests_ok": guard["all_requests_designated_model_and_low"],
            "plan_models_returned_match": guard["all_models_match"],
            "mapping_models_returned": mapping["summary"]["models_returned"],
        },
        "spend_usd": round(plan_summary["spend_usd"] + mapping["summary"]["cost_usd"], 6),
        "facet_counts": {task_id: row["facet_count"] for task_id, row in plan_summary["units"].items()},
        "mapping_disagreements": mapping["summary"]["disagreement_count"],
    }
    verdict["pass"] = all(line["pass"] for line in verdict["lines"].values()) and verdict["model_identity"]["pass"]
    (OUT.parent / "direction_gate_verdict.json").write_text(json.dumps(verdict, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(verdict, ensure_ascii=False, indent=1))
    return 0 if verdict["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
