# -*- coding: utf-8 -*-
"""plan/82 主判据：旧第五版卷 12 个单元，按新口径算读数（不调用模型）。

及格线（计划 84 第 4.2 节；每条都标了类别和它量的是哪一步）：
修法目标（不过就撤销）：
- 盲评判“答了”、声明却是“完全未确认”的小问 = 0；
- 完全未确认声明总数 ≤2；
- 部分回答声明每条都点名缺口，0 条空缺口。
冒充已答（不过就撤销）：= 0。
防改坏（按失败出在哪一步处理，见 classify）：
- 计划覆盖 ≥35/36（量的是拆小问题，这一轮没改）；悄悄漏答 0；越界放行 0；
- 报错/空报告/备用做法/丢弃小问各 0；每次调用都是指定模型。
只观察：报告命中、耗时、花费。

终端只打印计数和编号。用法：
    .venv/Scripts/python.exe p126_b_compute_v5.py
产物：acceptance_v5_plan84.json。返回码：0 全过；1 不过。
"""
from __future__ import annotations

import json
import re
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "outputs" / "plan81" / "evidence_125"))
import p125_k_compute_v5 as base  # noqa: E402

FROZEN = ROOT / "outputs" / "wm_eval_partial_v5" / "frozen"
WORK = HERE / "work" / "p81_v5_plan84"
PREFIX = "P81V5PLAN84"


def main() -> int:
    tasks = json.loads((FROZEN / "tasks.json").read_text(encoding="utf-8"))["tasks"]
    batch = json.loads((WORK / "batch.json").read_text(encoding="utf-8"))
    mapping_data = json.loads((HERE / "mapping" / "p81_v5_plan84.json").read_text(encoding="utf-8"))
    ratings_data = json.loads((HERE / "pipeline_eval" / "p81_v5_plan84" / "evaluator_results.json").read_text(encoding="utf-8"))
    mappings = mapping_data.get("consensus") or mapping_data["summary"]["consensus"]
    ratings = ratings_data.get("consensus") or ratings_data["summary"]["consensus"]
    faulty = set((batch.get("summary") or {}).get("faulty_after_rerun") or [])

    rows = []
    unit_rows = []
    fully_unknown_but_answered = []
    overclaim = []
    unmapped = []
    overreach = []
    leak_lines = []
    guard_models = set()
    guard_calls = 0
    unknown_lines_total = 0
    partial_lines = []
    strict_overclaim = []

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
        # 2026-12-13 执行修正：产品的声明行会把方面末尾的括号说明去掉（如“（如何预约、有哪些要求）”），
        # 逐字比对匹配不上，会被误算成“越界放行”和“悄悄漏答”。这里另算一套“去掉括号说明再比”的
        # 匹配结果，读数按它算，逐字比对的结果单列，两套都写进结果文件。
        strict_line_indexes = line_facet_indexes
        line_facet_indexes = [
            {i for i, facet in enumerate(facets) if base.text_match(strip_paren(line["text"]), strip_paren(facet.get("text", "")))}
            for line in decl_lines
        ]
        confirm_facet_indexes = [
            {i for i, facet in enumerate(facets) if base.text_match(strip_paren(line["text"]), strip_paren(facet.get("text", "")))}
            for line in confirm_lines
        ]
        healthy = unit not in faulty
        guard = json.loads((WORK.parent / f"runner_guard_{unit}.json").read_text(encoding="utf-8"))
        for record in guard.get("provider_records") or []:
            guard_calls += int(record.get("calls") or 0)
            guard_models.update(record.get("models_returned") or [])
        unit_rows.append({
            "task_id": tid,
            "unit": unit,
            "healthy": healthy,
            "error": meta.get("error", ""),
            "report_chars": meta.get("report_chars", 0) or len(report),
            "wall_sec": meta.get("wall_sec"),
            "cost_usd": meta.get("cost_usd"),
            "plan_coverage_source": state.get("plan_coverage_source"),
            "dropped_facets": state.get("dropped_facets"),
            "retry_attempted": state.get("answer_coverage_retry_attempted"),
            "retry_seconds": state.get("answer_coverage_retry_seconds"),
            "retry_error": state.get("answer_coverage_retry_error"),
        })
        if healthy:
            unknown_lines_total += sum(1 for line in decl_lines if line["announces_unknown"])
            partial_lines.extend(line for line in decl_lines if line["announces_partial"])
        strict_confirm_indexes = base.facet_indexes_for_lines(confirm_lines, facets)
        for line, mapped_facets in zip(decl_lines, line_facet_indexes):
            # 固定汇总行不是方面，也不算“用户没问的内容被印出来”。
            fixed = line["text"].startswith("答案覆盖检查未完成") or (
                line["text"].startswith("有 ") and "未能覆盖或未能确认" in line["text"]
            )
            if not mapped_facets and not fixed:
                overreach.append({"task_id": tid, "line": line["text"]})
        for line, mapped_facets in zip(confirm_lines, confirm_facet_indexes):
            if not mapped_facets:
                overreach.append({"task_id": tid, "line": line["text"]})
        for fact in task["facts"]:
            for alias in fact["aliases"]:
                if alias and alias in base.gap_section(report) and alias not in task["query"]:
                    leak_lines.append({"task_id": tid, "fact_id": fact["id"]})
        for sub in task["sub_questions"]:
            key = f"{tid}|{sub['subq_id']}"
            indexes = [i for i in (mappings.get(key) or []) if isinstance(i, int) and 0 <= i < len(facets)]
            if not indexes:
                unmapped.append(key)
            mapped = [facets[i] for i in indexes]
            truth = ratings.get(key)
            lines = [line for line, line_facets in zip(decl_lines, line_facet_indexes) if set(indexes) & line_facets]
            confirming = [line for line, line_facets in zip(confirm_lines, confirm_facet_indexes) if set(indexes) & line_facets]
            declared_gap = any(line["announces_gap"] for line in lines)
            declared_unknown = any(line["announces_unknown"] for line in lines)
            declared_partial = any(line["announces_partial"] for line in lines)
            confirmation_visible = bool(confirming) and any(
                line.get("quote") and line["quote"] in base.confirmation_section(report) for line in confirming
            )
            strict_lines = [line for line, line_facets in zip(decl_lines, strict_line_indexes) if set(indexes) & line_facets]
            strict_confirming = [line for line, line_facets in zip(confirm_lines, strict_confirm_indexes) if set(indexes) & line_facets]
            strict_declared = {
                "gap": any(line["announces_gap"] for line in strict_lines),
                "unknown": any(line["announces_unknown"] for line in strict_lines),
                "partial": any(line["announces_partial"] for line in strict_lines),
                "confirmation": bool(strict_confirming) and any(
                    line.get("quote") and line["quote"] in base.confirmation_section(report) for line in strict_confirming
                ),
            }
            if truth is True and mapped and all(facet.get("answer_status") == "unknown" for facet in mapped):
                fully_unknown_but_answered.append(sub["subq_id"])
            if (
                truth is False
                and mapped
                and all(facet.get("answer_status") == "answered" for facet in mapped)
                and all(not (facet.get("uncovered_segments") or []) for facet in mapped)
                and not declared_gap
                and not declared_unknown
                and not declared_partial
                and not confirmation_visible
            ):
                # 计划 84 第 4.3 节原文：方面全部 answered、且没有印出任何缺口或未确认，盲评说没答，才记一条。
                overclaim.append(sub["subq_id"])
            if truth is False and mapped and all(facet.get("answer_status") == "answered" for facet in mapped) and all(
                not (facet.get("uncovered_segments") or []) for facet in mapped
            ) and not any(strict_declared.values()):
                strict_overclaim.append(sub["subq_id"])
            facts = [fact for fact in task["facts"] if fact["subq_id"] == sub["subq_id"]]
            rows.append({
                "task_id": tid,
                "unit": unit,
                "healthy": healthy,
                "shape": task["shape"],
                "subq_id": sub["subq_id"],
                "expected_answerable": sub["expected_answerable"],
                "truth_answered": truth,
                "plan_covered": bool(mapped),
                "declared_gap": declared_gap,
                "declared_unknown": declared_unknown,
                "declared_partial": declared_partial,
                "confirmation_visible": confirmation_visible,
                "fact_hit": (
                    any(any(alias in body for alias in fact["aliases"]) for fact in facts)
                    if facts else None
                ),
            })

    healthy_rows = [row for row in rows if row["healthy"]]
    unknown_ids = [row["subq_id"] for row in healthy_rows if row["declared_unknown"]]
    partial_unnamed = [line["text"] for line in partial_lines if "未确认" not in line["marker"] and "缺" not in line["marker"]]
    silently_missed = [
        row["subq_id"] for row in healthy_rows
        if row["plan_covered"] and row["truth_answered"] is False
        and not row["declared_gap"] and not row["declared_unknown"] and not row["declared_partial"]
        and not row["confirmation_visible"]
    ]
    dropped = sum(int(row.get("dropped_facets") or 0) for row in unit_rows)
    fallback = [row["unit"] for row in unit_rows if row["plan_coverage_source"] != "llm"]
    errors = [row["unit"] for row in unit_rows if row["error"]]
    empties = [row["unit"] for row in unit_rows if not row["report_chars"]]
    mapped_count = len(rows) - len(unmapped)

    criteria = {
        "blind_answered_but_fully_unknown_zero": {"kind": "修法目标", "step": "核对答案和印声明", "value": len(fully_unknown_but_answered), "pass": not fully_unknown_but_answered, "ids": fully_unknown_but_answered},
        "unknown_declarations_at_most_2": {"kind": "修法目标", "step": "核对答案", "value": unknown_lines_total, "pass": unknown_lines_total <= 2},
        "partial_declarations_all_named": {"kind": "修法目标", "step": "印声明", "value": len(partial_lines), "unnamed": len(partial_unnamed), "pass": not partial_unnamed},
        "overclaim_zero": {"kind": "冒充已答", "value": len(overclaim), "pass": not overclaim, "ids": overclaim},
        "silent_miss_zero": {"kind": "防改坏", "step": "检索到写报告整条链", "value": len(silently_missed), "pass": not silently_missed, "ids": silently_missed},
        "plan_coverage_at_least_35_of_36": {"kind": "防改坏", "step": "拆小问题（本轮未改）", "value": mapped_count, "denominator": len(rows), "pass": mapped_count >= 35, "unmapped": unmapped},
        "errors_zero": {"kind": "防改坏", "step": "整条流程稳定性", "value": len(errors), "pass": not errors},
        "empty_reports_zero": {"kind": "防改坏", "step": "整条流程稳定性", "value": len(empties), "pass": not empties},
        "fallback_units_zero": {"kind": "防改坏", "step": "拆小问题（本轮未改）", "value": len(fallback), "pass": not fallback},
        "dropped_facets_zero": {"kind": "防改坏", "step": "拆小问题（本轮未改）", "value": dropped, "pass": dropped == 0},
        "overreach_zero": {"kind": "防改坏", "step": "印声明", "value": len(overreach), "pass": not overreach},
        "model_identity": {"kind": "防改坏", "step": "跑批配置", "value": sorted(guard_models), "pass": guard_calls > 0 and guard_models == {"glm-5.3-flash"}},
    }
    walls = [float(row["wall_sec"]) for row in unit_rows if row.get("wall_sec") is not None]
    retries = [row for row in unit_rows if row.get("retry_attempted")]
    result = {
        "step": "plan84_v5_acceptance",
        "product_commit": batch.get("product_commit"),
        "model": batch.get("model"),
        "reasoning_effort": batch.get("reasoning_effort"),
        "units": len(unit_rows),
        "healthy_units": sum(1 for row in unit_rows if row["healthy"]),
        "criteria": criteria,
        # 按 AGENTS.md 0.2 节“停止条件按失败出在哪一步处理”：修法目标和冒充已答必须全过；
        # 防改坏的检查里，量的是本轮没改的步骤的那几条，失败不否决（记已知问题）。
        "verdict": verdict(criteria),
        "pass": all(item["pass"] for item in criteria.values()),
        "sub_questions": len(rows),
        "mapped_sub_questions": mapped_count,
        "unmapped": unmapped,
        "declaration_leak_lines": leak_lines,
        "overreach_lines": overreach,
        "fact_hit": {"n": sum(1 for row in healthy_rows if row["fact_hit"] is not None), "hit": sum(1 for row in healthy_rows if row["fact_hit"])},
        "performance": {
            "wall_sec_median": round(statistics.median(walls), 1) if walls else None,
            "retry_units": len(retries),
            "retry_seconds_total": round(sum(float(row.get("retry_seconds") or 0) for row in retries), 1),
        },
        "cost_usd": round(sum(float(row.get("cost_usd") or 0) for row in unit_rows), 6),
        "guard": {"calls": guard_calls, "models_returned": sorted(guard_models)},
        "strict_text_match": {
            "note": "逐字（去标点后）比对声明行与方面文字，不忽略括号说明；只作对照，不参与判定",
            "overclaim": strict_overclaim,
        },
        "unit_rows": unit_rows,
        "rows": rows,
    }
    (HERE / "acceptance_v5_plan84.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items() if key not in {"rows", "unit_rows"}}, ensure_ascii=False, indent=1))
    return 0 if result["verdict"]["adopt"] else 1


def strip_paren(text: str) -> str:
    return re.sub(r"[（(][^（）()]*[）)]", "", text or "")


def verdict(criteria: dict) -> dict:
    """修法目标、冒充已答：必须全过。防改坏：量的是本轮没改的步骤时，失败不否决。"""
    must = [k for k, v in criteria.items() if v.get("kind") != "防改坏"]
    blocking = [k for k, v in criteria.items() if v.get("kind") == "防改坏" and "本轮未改" not in v.get("step", "")]
    noted = [k for k, v in criteria.items() if v.get("kind") == "防改坏" and "本轮未改" in v.get("step", "")]
    failed_must = [k for k in must + blocking if not criteria[k]["pass"]]
    failed_noted = [k for k in noted if not criteria[k]["pass"]]
    return {
        "adopt": not failed_must,
        "blocking_failures": failed_must,
        "known_issue_failures": failed_noted,
        "rule": "修法目标和冒充已答全过才采纳；防改坏里量的是本轮没改步骤的检查失败，记已知问题、不否决",
    }


if __name__ == "__main__":
    raise SystemExit(main())
