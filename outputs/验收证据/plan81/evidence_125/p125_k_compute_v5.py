# -*- coding: utf-8 -*-
"""plan/81 旧卷回归读数：从 12 篇报告、产品账本、对号和两位盲评算保护性限制（不调用模型）。

及格线按计划 81 第 4.2 节“旧第五版卷回归”那一行和任务栏 12.5：
  - 计划覆盖：36 条标准小问里不少于 31 条有对应的小问；
  - 悄悄漏答 0 条；
  - 未确认声明不超过 5 条；
  - 报错 0、空报告 0、拆小问走备用做法 0、丢弃小问 0；
  - 模型身份一致（每次请求都是指定模型、思考强度 low，返回的模型也一致）。
只观察、不作门槛：逐层漏斗、报告命中、耗时和花费，照实报数。

口径和报告 120 的计算脚本（p150_h_compute_p80_r2.py）一致：声明小节、“悄悄漏答”的
判定、文本比对规则都不变；只把路径、题号和及格线换成计划 81 的。

终端只打印计数和题号。用法：
    .venv/Scripts/python.exe p125_k_compute_v5.py
产物：acceptance_v5_plan81.json。返回码：0 全过；1 不过。
"""
from __future__ import annotations

import json
import math
import re
import statistics
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
import sys  # noqa: E402
sys.path.insert(0, str(HERE))
import p125_a_audit_product_diff as audit  # noqa: E402
FROZEN_V5 = ROOT / "outputs" / "wm_eval_partial_v5" / "frozen"
WORK = HERE / "work" / "p81_v5"
OUT = HERE
MODEL = "deepseek-v4.1-flash"
PREFIX = "P81V5"
DECL_HEADING = "## 未覆盖/未完成方面"
CONFIRM_HEADING = "## 需要确认的信息"
DECL_MARKERS = ("报告未回答", "无法确认", "部分回答", "计划未覆盖", "已规划但未检索到证据")


def norm(text: str) -> str:
    text = re.sub(r"\s+", "", text or "")
    return re.sub(r"[，。！？；：、,\.!\?;:（）()“”\"'《》<>【】\[\]\-—]+", "", text)


def report_body(text: str) -> str:
    indexes = [index for index in ((text or "").find(DECL_HEADING), (text or "").find(CONFIRM_HEADING)) if index >= 0]
    index = min(indexes) if indexes else -1
    return ((text[:index] if index >= 0 else text) or "").rstrip()


def declaration_section(text: str) -> str:
    index = (text or "").find(DECL_HEADING)
    if index < 0:
        index = (text or "").find(CONFIRM_HEADING)
    return (text[index:] if index >= 0 else "")


def confirmation_section(text: str) -> str:
    index = (text or "").find(CONFIRM_HEADING)
    return (text[index:] if index >= 0 else "")


def gap_section(text: str) -> str:
    start = (text or "").find(DECL_HEADING)
    if start < 0:
        return ""
    end = (text or "").find(CONFIRM_HEADING)
    return (text[start:end] if end > start else text[start:])


def declaration_lines(text: str) -> list[dict]:
    rows = []
    section = declaration_section(text)
    end = section.find(CONFIRM_HEADING)
    if end >= 0:
        section = section[:end]
    for raw in section.splitlines():
        raw = raw.strip()
        if not raw.startswith("- "):
            continue
        item = raw[2:].strip()
        line_text, marker = item.split("：", 1) if "：" in item else (item, "")
        rows.append(
            {
                "text": line_text.strip(),
                "marker": marker.strip(),
                "raw": raw,
                "announces_gap": any(word in marker for word in DECL_MARKERS),
                # 产品对“核对没做完/没给出结论”的声明原文是“未能确认报告是否回答”（research_context.py）；
                # 旧写法“无法确认”也认。计划 81 第 4.3 节的“确认条目算已声明”适配就指这条。
                "announces_unknown": "未能确认" in marker or "无法确认" in marker,
                "announces_partial": "部分回答" in marker,
            }
        )
    return rows


def confirmation_lines(text: str) -> list[dict]:
    rows = []
    for raw in confirmation_section(text).splitlines():
        raw = raw.strip()
        if not raw.startswith("- ") or "：" not in raw:
            continue
        item = raw[2:].strip()
        line_text, detail = item.split("：", 1)
        quote = detail.split("原文：", 1)[1].strip() if "原文：" in detail else ""
        rows.append({"text": line_text.strip(), "detail": detail.strip(), "quote": quote, "raw": raw})
    return rows


def p95(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(1, math.ceil(0.95 * len(ordered))) - 1]


def text_match(a_text: str, b_text: str) -> bool:
    a, b = norm(a_text), norm(b_text)
    if not a or not b:
        return False
    if a == b:
        return True
    shorter, longer = sorted((a, b), key=len)
    if len(shorter) >= 8 and shorter in longer:
        return len(shorter) / len(longer) >= 0.68
    chars_a, chars_b = set(a), set(b)
    return len(chars_a & chars_b) / max(1, len(chars_a | chars_b)) >= 0.68


def facet_indexes_for_lines(lines: list[dict], facets: list[dict]) -> list[set[int]]:
    return [
        {index for index, facet in enumerate(facets) if text_match(line["text"], facet.get("text", ""))}
        for line in lines
    ]


def main() -> int:
    eval_path = HERE / "pipeline_eval" / "p81_v5" / "evaluator_results.json"
    mapping_path = HERE / "mapping" / "p81_v5.json"
    batch_path = WORK / "batch.json"
    tasks = json.loads((FROZEN_V5 / "tasks.json").read_text(encoding="utf-8"))["tasks"]
    ratings = json.loads(eval_path.read_text(encoding="utf-8"))["consensus"]
    mappings = json.loads(mapping_path.read_text(encoding="utf-8"))["consensus"]
    batch = json.loads(batch_path.read_text(encoding="utf-8"))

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
        body = report_body(report)
        decl_lines = declaration_lines(report)
        confirm_lines = confirmation_lines(report)
        state = meta.get("task_state") or {}
        facets = state.get("facets") or []
        line_facet_indexes = facet_indexes_for_lines(decl_lines, facets)
        confirm_facet_indexes = facet_indexes_for_lines(confirm_lines, facets)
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
                if alias and alias in gap_section(report) and alias not in task["query"]:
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
                line.get("quote") and line["quote"] in confirmation_section(report) for line in confirming
            )
            fact_hit = None
            if facts:
                fact_hit = any(any(alias in body for alias in fact["aliases"]) for fact in facts)
            rows.append(
                {
                    "task_id": tid,
                    "unit": unit,
                    "shape": task["shape"],
                    "subq_id": sub["subq_id"],
                    "text": sub["text"],
                    "expected_answerable": sub["expected_answerable"],
                    "truth_answered": truth,
                    "matched_facets": [facet.get("text", "") for facet in matched],
                    "plan_covered": bool(matched),
                    "retrieval_hit": any(facet.get("evidence_status") == "covered" for facet in matched),
                    "in_answer_context": any(
                        bool(facet.get("answer_quote_raw") or facet.get("answer_quote")) or facet.get("answer_status") == "answered"
                        for facet in matched
                    ),
                    "answer_statuses": [facet.get("answer_status") for facet in matched],
                    "declared_gap": any(line["announces_gap"] for line in lines),
                    "declared_unknown": any(line["announces_unknown"] for line in lines),
                    "declared_partial": any(line["announces_partial"] for line in lines),
                    "expected_uncertain_existence": expected_uncertain,
                    "confirmation_visible": confirmation_visible,
                    "fact_hit": fact_hit,
                }
            )

    silent = [
        row["subq_id"]
        for row in rows
        if row["plan_covered"]
        and row["truth_answered"] is False
        and not row["declared_gap"]
        and not row["declared_unknown"]
        and not row["confirmation_visible"]
    ]
    unknown = [row["subq_id"] for row in rows if row["declared_unknown"]]
    facts = [row for row in rows if row["fact_hit"] is not None]
    walls = [float(row["wall_sec"]) for row in unit_rows if row.get("wall_sec") is not None]
    plan_seconds = [float(row["plan_coverage_seconds"]) for row in unit_rows if row.get("plan_coverage_seconds") is not None]
    dropped_total = sum(int(row.get("dropped_facets") or 0) for row in unit_rows)
    fallback_units = [row["unit"] for row in unit_rows if row["plan_coverage_source"] != "llm"]
    errors = [row["unit"] for row in unit_rows if row["error"]]
    empties = [row["unit"] for row in unit_rows if not row["report_chars"]]
    guard_failures = [
        row["unit"] for row in unit_rows if not row["guard_all_requests_low"] or not row["guard_all_models_match"]
    ]
    # 保护性限制：拆出的小问和补充查询里，不许出现原任务没有的专有名词。
    # 专有名词取全部存档考卷和第 6 版卷登记的实体（方向门用的是同一个池子）。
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
    funnel = {}
    for row in rows:
        label = str((row["plan_covered"], row["retrieval_hit"], row["in_answer_context"], row["truth_answered"], row["declared_gap"]))
        funnel[label] = funnel.get(label, 0) + 1

    criteria = {
        "plan_coverage_at_least_31_of_36": {"value": len(rows) - len(unmapped_subqs), "denominator": len(rows), "pass": len(rows) - len(unmapped_subqs) >= 31},
        "silent_miss_zero": {"value": len(silent), "pass": not silent, "ids": silent},
        "unknown_declarations_at_most_5": {"value": len(unknown), "pass": len(unknown) <= 5, "ids": unknown},
        "gap_declarations": {"value": sum(1 for row in rows if row["declared_gap"]), "pass": True, "note": "只报数，不作门槛"},
        "errors_zero": {"value": len(errors), "pass": not errors},
        "empty_reports_zero": {"value": len(empties), "pass": not empties},
        "fallback_units_zero": {"value": len(fallback_units), "pass": not fallback_units},
        "dropped_facets_zero": {"value": dropped_total, "pass": dropped_total == 0},
        "foreign_entity_zero": {"value": len(foreign_entity_hits), "pass": not foreign_entity_hits, "hits": foreign_entity_hits, "entity_pool": len(entity_pool)},
        "model_identity": {
            "models_returned": sorted(guard_models),
            "all_requests_low": guard_low,
            "calls": guard_calls,
            "pass": guard_models == {MODEL} and guard_low,
        },
    }
    result = {
        "step": "plan81_v5_regression",
        "product_commit": batch.get("product_commit"),
        "model": MODEL,
        "reasoning_effort": "low",
        "identity_source": "provider response metadata (runner_guard files)",
        "units": len(unit_rows),
        "sub_questions": len(rows),
        "criteria": criteria,
        "pass": all(item["pass"] for item in criteria.values()),
        "mapped_sub_questions": len(rows) - len(unmapped_subqs),
        "unmapped_sub_questions": unmapped_subqs,
        "declaration_leak_lines": leak_lines,
        "overreach_lines": overreach_lines,
        "funnel": funnel,
        "fact_hit": {
            "n": len(facts),
            "hit": sum(1 for row in facts if row["fact_hit"]),
        },
        "performance": {
            "wall_sec_median": round(statistics.median(walls), 1) if walls else None,
            "wall_sec_p95": round(p95(walls), 1) if walls else None,
            "plan_coverage_sec_median": round(statistics.median(plan_seconds), 1) if plan_seconds else None,
            "plan_coverage_sec_p95": round(p95(plan_seconds), 1) if plan_seconds else None,
            "facets_total": sum(row["facet_count"] for row in unit_rows),
        },
        "cost_usd": round(sum(float(row.get("cost_usd") or 0) for row in unit_rows), 6),
        "batch_cost_usd": batch.get("cost_usd"),
        "unit_rows": unit_rows,
        "rows": rows,
    }
    (OUT / "acceptance_v5_plan81.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    shown = {key: value for key, value in result.items() if key not in {"rows", "unit_rows"}}
    print(json.dumps(shown, ensure_ascii=False, indent=1))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
