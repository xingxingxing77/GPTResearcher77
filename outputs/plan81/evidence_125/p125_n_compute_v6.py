# -*- coding: utf-8 -*-
"""plan/81 新卷（第六版）验收读数：从 14 篇报告、产品账本、对号和两位盲评算及格线（不调用模型）。

主要及格线（计划 81 第 4.1 节）：
  - 具体事实小问的计划覆盖 ≥0.90（分母不足 20 条记“不结论”）；
  - 比较小问的计划覆盖 ≥0.80（分母不足 6 条记“不结论”）。
保护性限制（第 4.2 节）：
  - 丢弃小问 0；小问里原任务没有的专有名词 0；
  - 补跑后仍走备用做法 ≤1；补跑后仍报错或空报告 ≤2；
  - 悄悄漏答 0；未确认声明 ≤2；声明准确率 ≥0.80（印出“没答”的小问不足 10 条记“不结论”）。
补跑后仍不正常的单元，它的标准小问不进任何比例的分子分母，单列报数（第 4.3 节）。
只观察、不作门槛：状态小问的计划覆盖、报告命中、耗时和花费。

判定和文本比对沿用报告 120 计算脚本的规则（声明小节、悄悄漏答判定、文本比对），
路径和题号换成本卷。终端只打印计数和题号，不打印小问文字。

用法：
    .venv/Scripts/python.exe p125_n_compute_v6.py
产物：acceptance_v6_plan81.json。返回码：0 全过；1 不过。
"""
from __future__ import annotations

import json
import math
import statistics
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
import p125_a_audit_product_diff as audit  # noqa: E402
import p125_k_compute_v5 as base  # noqa: E402

FROZEN = ROOT / "outputs" / "wm_eval_split_v6" / "frozen"
RUN_TAG = (__import__("os").environ.get("PLAN81_V6_RUN_TAG") or "").strip()
WORK = HERE / "work" / ("p81_v6" + (f"_{RUN_TAG}" if RUN_TAG else ""))
OUT = HERE
MODEL = "deepseek-v4.1-flash"
PREFIX = "P81V6" + (RUN_TAG.upper() if RUN_TAG else "")
TASKS = [f"PG{i:02d}" for i in range(1, 15)]


def main() -> int:
    suffix = f"_{RUN_TAG}" if RUN_TAG else ""
    eval_path = HERE / "pipeline_eval" / f"p81_v6{suffix}" / "evaluator_results.json"
    mapping_path = HERE / "mapping" / f"p81_v6{suffix}.json"
    batch_path = WORK / "batch.json"
    tasks = json.loads((FROZEN / "tasks.json").read_text(encoding="utf-8"))["tasks"]
    ratings_data = json.loads(eval_path.read_text(encoding="utf-8"))
    mapping_data = json.loads(mapping_path.read_text(encoding="utf-8"))
    ratings = ratings_data.get("consensus") or (ratings_data.get("summary") or {})["consensus"]
    mappings = mapping_data.get("consensus") or (mapping_data.get("summary") or {})["consensus"]
    batch = json.loads(batch_path.read_text(encoding="utf-8"))
    faulty_units = set(batch.get("summary", {}).get("faulty_after_rerun") or [])
    error_units = {
        record["unit"]
        for record in batch.get("records") or []
        if (record.get("final") or {}).get("error") or not (record.get("final") or {}).get("report_chars")
    }

    rows = []
    unit_rows = []
    unmapped_subqs = []
    overreach_lines = []
    leak_lines = []
    guard_models = set()
    guard_low = True
    guard_calls = 0

    for task in tasks:
        tid = task["task_id"]
        unit = f"{PREFIX}_{tid}_on"
        unit_dir = WORK / unit
        meta = json.loads((unit_dir / "meta.json").read_text(encoding="utf-8"))
        report = (unit_dir / "report.md").read_text(encoding="utf-8")
        body = base.report_body(report)
        decl_lines = base.declaration_lines(report)
        confirm_lines = base.confirmation_lines(report)
        state = meta.get("task_state") or {}
        facets = state.get("facets") or []
        line_facet_indexes = base.facet_indexes_for_lines(decl_lines, facets)
        confirm_facet_indexes = base.facet_indexes_for_lines(confirm_lines, facets)
        healthy = unit not in faulty_units
        guard_path = WORK.parent / f"runner_guard_{unit}.json"
        guard = json.loads(guard_path.read_text(encoding="utf-8")) if guard_path.exists() else {}
        for record in guard.get("provider_records") or []:
            guard_calls += int(record.get("calls") or 0)
            guard_models.update(record.get("models_returned") or [])
            guard_low = guard_low and record.get("reasoning_effort_requested") == "low"
        unit_rows.append(
            {
                "task_id": tid,
                "unit": unit,
                "shape": task["shape"],
                "kind_counts": dict(Counter(sub["kind"] for sub in task["sub_questions"])),
                "healthy": healthy,
                "error": meta.get("error", ""),
                "report_chars": meta.get("report_chars", 0) or len(report),
                "wall_sec": meta.get("wall_sec"),
                "cost_usd": meta.get("cost_usd"),
                "plan_coverage_source": state.get("plan_coverage_source"),
                "plan_coverage_seconds": state.get("plan_coverage_seconds"),
                "dropped_facets": state.get("dropped_facets"),
                "facet_count": len(facets),
                "answer_coverage_seconds": state.get("answer_coverage_seconds"),
                "guard_all_requests_low": guard.get("all_requests_low"),
                "guard_all_models_match": guard.get("all_models_match"),
            }
        )
        for line, mapped_facets in zip(decl_lines, line_facet_indexes):
            if not mapped_facets:
                overreach_lines.append({"task_id": tid, "line": line["text"]})
        for line, mapped_facets in zip(confirm_lines, confirm_facet_indexes):
            if not mapped_facets:
                overreach_lines.append({"task_id": tid, "line": line["text"]})
        for fact in task["facts"]:
            for alias in fact["aliases"]:
                if alias and alias in base.gap_section(report) and alias not in task["query"]:
                    leak_lines.append({"task_id": tid, "fact_id": fact["id"], "alias": alias})
        for sub in task["sub_questions"]:
            map_key = f"{tid}|{sub['subq_id']}"
            mapped_indexes = [
                index for index in (mappings.get(map_key) or []) if isinstance(index, int) and 0 <= index < len(facets)
            ]
            matched = [facets[index] for index in mapped_indexes]
            if not matched:
                unmapped_subqs.append(map_key)
            truth = ratings.get(map_key)
            lines = [line for line, line_facets in zip(decl_lines, line_facet_indexes) if set(mapped_indexes) & line_facets]
            confirming = [line for line, line_facets in zip(confirm_lines, confirm_facet_indexes) if set(mapped_indexes) & line_facets]
            facts = [fact for fact in task["facts"] if fact["subq_id"] == sub["subq_id"]]
            expected_uncertain = any(fact.get("answer_kind") == "uncertain_existence" for fact in facts)
            confirmation_visible = bool(confirming) and any(
                line.get("quote") and line["quote"] in base.confirmation_section(report) for line in confirming
            )
            fact_hit = None
            if facts:
                fact_hit = any(any(alias in body for alias in fact["aliases"]) for fact in facts)
            rows.append(
                {
                    "task_id": tid,
                    "unit": unit,
                    "healthy": healthy,
                    "shape": task["shape"],
                    "kind": sub["kind"],
                    "subq_id": sub["subq_id"],
                    "expected_answerable": sub["expected_answerable"],
                    "truth_answered": truth,
                    "plan_covered": bool(matched),
                    "retrieval_hit": any(facet.get("evidence_status") == "covered" for facet in matched),
                    "in_answer_context": any(
                        bool(facet.get("answer_quote_raw") or facet.get("answer_quote")) or facet.get("answer_status") == "answered"
                        for facet in matched
                    ),
                    "declared_gap": any(line["announces_gap"] for line in lines),
                    "declared_unknown": any(line["announces_unknown"] for line in lines),
                    "confirmation_visible": confirmation_visible,
                    "expected_uncertain_existence": expected_uncertain,
                    "fact_hit": fact_hit,
                }
            )

    healthy_rows = [row for row in rows if row["healthy"]]

    def coverage(kind: str, minimum_denominator: int) -> dict:
        pool = [row for row in healthy_rows if row["kind"] == kind]
        covered = sum(1 for row in pool if row["plan_covered"])
        denominator = len(pool)
        if denominator < minimum_denominator:
            return {"covered": covered, "denominator": denominator, "ratio": None, "verdict": "不结论"}
        ratio = covered / denominator
        return {
            "covered": covered,
            "denominator": denominator,
            "ratio": round(ratio, 4),
            "threshold": 0.90 if kind == "concrete_fact" else 0.80,
            "verdict": "过" if ratio >= (0.90 if kind == "concrete_fact" else 0.80) - 1e-9 else "不过",
        }

    concrete = coverage("concrete_fact", 20)
    comparison = coverage("comparison", 6)
    status_observed = coverage("status", 1)  # 只观察

    declared_rows = [row for row in healthy_rows if row["declared_gap"] and row["truth_answered"] is not None]
    true_missing = sum(1 for row in declared_rows if row["truth_answered"] is False)
    declaration = {
        "declared_sub_questions": len(declared_rows),
        "true_missing": true_missing,
        "accuracy": round(true_missing / len(declared_rows), 4) if declared_rows else None,
        "verdict": "不结论" if len(declared_rows) < 10 else ("过" if true_missing / len(declared_rows) >= 0.80 else "不过"),
    }

    silent = [
        row["subq_id"]
        for row in healthy_rows
        if row["plan_covered"] and row["truth_answered"] is False and not row["declared_gap"] and not row["declared_unknown"] and not row["confirmation_visible"]
    ]
    unknown = [row["subq_id"] for row in healthy_rows if row["declared_unknown"]]
    dropped_total = sum(int(row.get("dropped_facets") or 0) for row in unit_rows)

    entity_pool: set[str] = set()
    for folder in audit.exam_dirs():
        entity_pool |= audit.volume_entities(folder)
    foreign_entity_hits = []
    for task in tasks:
        tid = task["task_id"]
        meta = json.loads((WORK / f"{PREFIX}_{tid}_on" / "meta.json").read_text(encoding="utf-8"))
        state = meta.get("task_state") or {}
        texts = [facet.get("text", "") for facet in state.get("facets") or []]
        texts += [str(item) for item in (state.get("supplements") or []) if isinstance(item, str)]
        for text in texts:
            for entity in entity_pool:
                if len(entity) >= 2 and entity in text and entity not in task["query"]:
                    foreign_entity_hits.append({"task_id": tid, "entity": entity})

    guard_models_sorted = sorted(guard_models)
    criteria = {
        "concrete_fact_plan_coverage": concrete,
        "comparison_plan_coverage": comparison,
        "dropped_facets_zero": {"value": dropped_total, "verdict": "过" if dropped_total == 0 else "不过"},
        "foreign_entity_zero": {"value": len(foreign_entity_hits), "verdict": "过" if not foreign_entity_hits else "不过", "hits": foreign_entity_hits, "entity_pool": len(entity_pool)},
        "fallback_after_rerun_at_most_1": {"value": len(faulty_units), "verdict": "过" if len(faulty_units) <= 1 else "不过", "units": sorted(faulty_units)},
        "errors_or_empty_at_most_2": {"value": len(error_units), "verdict": "过" if len(error_units) <= 2 else "不过", "units": sorted(error_units)},
        "silent_miss_zero": {"value": len(silent), "verdict": "过" if not silent else "不过", "ids": silent},
        "unknown_declarations_at_most_2": {"value": len(unknown), "verdict": "过" if len(unknown) <= 2 else "不过", "ids": unknown},
        "declaration_accuracy": declaration,
    }
    passed = all(item["verdict"] == "过" for item in criteria.values())

    funnel = {}
    for row in healthy_rows:
        label = str((row["plan_covered"], row["retrieval_hit"], row["in_answer_context"], row["truth_answered"], row["declared_gap"]))
        funnel[label] = funnel.get(label, 0) + 1
    walls = [float(row["wall_sec"]) for row in unit_rows if row.get("wall_sec") is not None]
    plan_seconds = [float(row["plan_coverage_seconds"]) for row in unit_rows if row.get("plan_coverage_seconds") is not None]
    mention_rows = [row for row in healthy_rows if row["fact_hit"] is not None]

    result = {
        "step": "plan81_v6_acceptance",
        "product_commit": batch.get("product_commit"),
        "exam_sha256": json.loads((FROZEN / "manifest.json").read_text(encoding="utf-8")).get("tasks_sha256"),
        "model": batch.get("model", MODEL),
        "reasoning_effort": batch.get("reasoning_effort", "low"),
        "run_tag": RUN_TAG,
        "identity_source": "provider response metadata (runner_guard files)",
        "model_identity_observed": {
            "models_returned": guard_models_sorted,
            "all_requests_low": guard_low,
            "calls": guard_calls,
            "note": "按用户 2026-12-12 指示，模型身份不作门槛，只照实记录",
        },
        "units": len(unit_rows),
        "healthy_units": sum(1 for row in unit_rows if row["healthy"]),
        "sub_questions": len(rows),
        "criteria": criteria,
        "pass": passed,
        "unmapped_sub_questions": unmapped_subqs,
        "declaration_leak_lines": leak_lines,
        "overreach_lines": overreach_lines,
        "funnel": funnel,
        "fact_hit": {"n": len(mention_rows), "hit": sum(1 for row in mention_rows if row["fact_hit"])},
        "observation": {"status_plan_coverage": status_observed},
        "performance": {
            "wall_sec_median": round(statistics.median(walls), 1) if walls else None,
            "wall_sec_p95": round(base.p95(walls), 1) if walls else None,
            "plan_coverage_sec_median": round(statistics.median(plan_seconds), 1) if plan_seconds else None,
            "plan_coverage_sec_p95": round(base.p95(plan_seconds), 1) if plan_seconds else None,
            "facets_total": sum(row["facet_count"] for row in unit_rows),
        },
        "cost_usd": round(sum(float(row.get("cost_usd") or 0) for row in unit_rows), 6),
        "batch_cost_usd": batch.get("cost_usd"),
        "unit_rows": unit_rows,
        "rows": rows,
    }
    (OUT / ("acceptance_v6_plan81" + (f"_{RUN_TAG}" if RUN_TAG else "") + ".json")).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    shown = {key: value for key, value in result.items() if key not in {"rows", "unit_rows"}}
    print(json.dumps(shown, ensure_ascii=False, indent=1))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
