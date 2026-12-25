# -*- coding: utf-8 -*-
"""Compute v5 pipeline acceptance metrics from reports, logs, and blind ratings."""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5" / "frozen"
BASE = ROOT / "outputs" / "plan80" / "evidence_123"
WORK = BASE / "work"
MODEL = "deepseek-v4.1-flash"
DECL_HEADING = "## 未覆盖/未完成方面"
CONFIRM_HEADING = "## 需要确认的信息"
DECL_MARKERS = ("报告未回答", "无法确认", "部分回答", "计划未覆盖", "已规划但未检索到证据")


def norm(text: str) -> str:
    text = re.sub(r"\s+", "", text or "")
    return re.sub(r"[，。！？；：、,\.!\?;:（）()“”\"'《》<>【】\[\]\-—]+", "", text)


def report_body(text: str) -> str:
    indexes = [
        index
        for index in ((text or "").find(DECL_HEADING), (text or "").find(CONFIRM_HEADING))
        if index >= 0
    ]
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
        if "：" in item:
            line_text, marker = item.split("：", 1)
        else:
            line_text, marker = item, ""
        rows.append(
            {
                "text": line_text.strip(),
                "marker": marker.strip(),
                "raw": raw,
                "announces_gap": any(marker_word in marker for marker_word in DECL_MARKERS),
                "announces_unknown": "无法确认" in marker,
                "announces_partial": "部分回答" in marker,
            }
        )
    return rows


def confirmation_lines(text: str) -> list[dict]:
    rows = []
    for raw in confirmation_section(text).splitlines():
        raw = raw.strip()
        if not raw.startswith("- "):
            continue
        item = raw[2:].strip()
        if "：" not in item:
            continue
        line_text, detail = item.split("：", 1)
        quote = detail.split("原文：", 1)[1].strip() if "原文：" in detail else ""
        rows.append(
            {
                "text": line_text.strip(),
                "detail": detail.strip(),
                "quote": quote,
                "raw": raw,
            }
        )
    return rows


def p95(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(1, math.ceil(0.95 * len(ordered))) - 1]


def text_match(a_text: str, b_text: str) -> bool:
    a = norm(a_text)
    b = norm(b_text)
    if not a or not b:
        return False
    if a == b:
        return True
    shorter, longer = sorted((a, b), key=len)
    if len(shorter) >= 8 and shorter in longer:
        return len(shorter) / len(longer) >= 0.68
    chars_a, chars_b = set(a), set(b)
    return len(chars_a & chars_b) / max(1, len(chars_a | chars_b)) >= 0.68


def matching_lines(lines: list[dict], text: str) -> list[dict]:
    return [line for line in lines if text_match(line["text"], text)]


def facet_indexes_for_lines(lines: list[dict], facets: list[dict]) -> list[set[int]]:
    result = []
    for line in lines:
        matches = {
            index
            for index, facet in enumerate(facets)
            if text_match(line["text"], facet.get("text", ""))
        }
        result.append(matches)
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pass-no", type=int, choices=[1, 2], required=True)
    args = parser.parse_args()
    out_root = "p80a"
    prefix = "P80A"
    eval_path = BASE / "pipeline_eval" / "p80a" / "evaluator_results.json"
    mapping_path = BASE / "mapping" / "p80a.json"
    tasks = json.loads((FROZEN / "tasks.json").read_text(encoding="utf-8"))["tasks"]
    ratings = json.loads(eval_path.read_text(encoding="utf-8"))["consensus"]
    mappings = json.loads(mapping_path.read_text(encoding="utf-8"))["consensus"]
    rows = []
    unit_rows = []
    unmapped_subqs = []
    overreach_lines = []
    leak_lines = []
    guard_calls = 0
    guard_models = set()
    guard_low = True

    for task in tasks:
        tid = task["task_id"]
        unit = f"{prefix}_{tid}_on"
        unit_dir = WORK / out_root / unit
        meta = json.loads((unit_dir / "meta.json").read_text(encoding="utf-8"))
        report = (unit_dir / "report.md").read_text(encoding="utf-8")
        body = report_body(report)
        decl_lines = declaration_lines(report)
        confirm_lines = confirmation_lines(report)
        state = meta.get("task_state") or {}
        facets = state.get("facets") or []
        line_facet_indexes = facet_indexes_for_lines(decl_lines, facets)
        confirm_facet_indexes = facet_indexes_for_lines(confirm_lines, facets)
        guard_path = WORK / f"runner_guard_{unit}.json"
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
                "answer_coverage_source": state.get("answer_coverage_source"),
                "answer_coverage_seconds": state.get("answer_coverage_seconds"),
                "answer_coverage_error": state.get("answer_coverage_error"),
                "declaration_gate_source": state.get("declaration_gate_source"),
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
                index
                for index in (mappings.get(map_key) or [])
                if isinstance(index, int) and 0 <= index < len(facets)
            ]
            matched = [facets[index] for index in mapped_indexes]
            if not matched:
                unmapped_subqs.append(f"{tid}|{sub['subq_id']}")
            truth = ratings.get(f"{tid}|{sub['subq_id']}")
            lines = [
                line
                for line, mapped_facets in zip(decl_lines, line_facet_indexes)
                if set(mapped_indexes) & mapped_facets
            ]
            confirming_lines = [
                line
                for line, mapped_facets in zip(confirm_lines, confirm_facet_indexes)
                if set(mapped_indexes) & mapped_facets
            ]
            declared_gap = any(line["announces_gap"] for line in lines)
            declared_unknown = any(line["announces_unknown"] for line in lines)
            declared_partial = any(line["announces_partial"] for line in lines)
            facts = [fact for fact in task["facts"] if fact["subq_id"] == sub["subq_id"]]
            expected_uncertain = any(
                fact.get("answer_kind") == "uncertain_existence" for fact in facts
            )
            # plan 80 prints confirmation entries as the declaration for uncertain
            # existence facets; the old answer_verified_by field is no longer set.
            confirmation_visible = bool(confirming_lines) and any(
                line.get("quote")
                and line["quote"] in confirmation_section(report)
                for line in confirming_lines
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
                    "asked_by_user": True,
                    "matched_facets": [facet.get("text", "") for facet in matched],
                    "plan_covered": bool(matched),
                    "retrieval_hit": any(facet.get("evidence_status") == "covered" for facet in matched),
                    "in_answer_context": any(
                        bool(facet.get("answer_quote_raw") or facet.get("answer_quote"))
                        or facet.get("answer_status") == "answered"
                        for facet in matched
                    ),
                    "answer_statuses": [facet.get("answer_status") for facet in matched],
                    "declared_gap": declared_gap,
                    "declared_unknown": declared_unknown,
                    "declared_partial": declared_partial,
                    "expected_uncertain_existence": expected_uncertain,
                    "confirmation_declared": confirmation_visible,
                    "confirmation_visible": confirmation_visible,
                    "fact_hit": fact_hit,
                }
            )

    def group(shape: str) -> list[dict]:
        return [row for row in rows if row["shape"] == shape]

    def declaration_accuracy(shape: str) -> dict:
        declared = [row for row in group(shape) if row["declared_gap"]]
        judged = [row for row in declared if row["truth_answered"] is not None]
        true_missing = [row for row in judged if row["truth_answered"] is False]
        denominator = len(judged)
        accuracy = round(len(true_missing) / denominator, 4) if denominator else None
        return {
            "declared_subqs": len(declared),
            "judged": denominator,
            "true_missing": len(true_missing),
            "accuracy": accuracy,
            "pass": accuracy is not None and denominator > 0 and accuracy >= 0.80,
        }

    def hit_rate(shape: str) -> dict:
        values = [row["fact_hit"] for row in group(shape) if row["fact_hit"] is not None]
        return {
            "n": len(values),
            "hit": sum(1 for value in values if value),
            "rate": round(sum(1 for value in values if value) / len(values), 4) if values else None,
        }

    def funnel(shape: str) -> dict:
        result = {}
        for row in group(shape):
            key = (
                row["plan_covered"],
                row["retrieval_hit"],
                row["in_answer_context"],
                row["truth_answered"],
                row["declared_gap"],
            )
            label = str(key)
            result[label] = result.get(label, 0) + 1
        return result

    silent = [
        row["subq_id"]
        for row in rows
        if (
            row["plan_covered"]
            and row["truth_answered"] is False
            and not row["declared_gap"]
            and not row["confirmation_visible"]
        )
    ]
    unknown = [row["subq_id"] for row in rows if row["declared_unknown"]]
    information = [
        row["subq_id"]
        for row in rows
        if row["truth_answered"] is False and row["declared_gap"]
    ]
    answerable_errors = [
        row["subq_id"] for row in rows if row["expected_answerable"] and row["truth_answered"] is not True
    ]
    missing_errors = [
        row["subq_id"] for row in rows if not row["expected_answerable"] and row["truth_answered"] is not False
    ]
    walls = [float(row["wall_sec"]) for row in unit_rows if row.get("wall_sec") is not None]
    coverage_seconds = [
        float(row["answer_coverage_seconds"] or 0)
        for row in unit_rows
        if row.get("answer_coverage_seconds") is not None
    ]
    plan_seconds = [
        float(row["plan_coverage_seconds"] or 0)
        for row in unit_rows
        if row.get("plan_coverage_seconds") is not None
    ]
    partial = declaration_accuracy("partial")
    confirmation_rows = [
        row for row in rows if row["expected_uncertain_existence"]
    ]
    confirmation_visible_rows = [
        row
        for row in confirmation_rows
        if row["confirmation_visible"]
        and "answered" in row["answer_statuses"]
    ]
    confirmation_accuracy = {
        "n": len(confirmation_rows),
        "visible": len(confirmation_visible_rows),
        "accuracy": (
            round(len(confirmation_visible_rows) / len(confirmation_rows), 4)
            if confirmation_rows
            else None
        ),
        "criterion": ">=0.80",
        "pass": bool(confirmation_rows)
        and len(confirmation_visible_rows) / len(confirmation_rows) >= 0.80,
        "missing_subquestions": [
            row["subq_id"]
            for row in confirmation_rows
            if row not in confirmation_visible_rows
        ],
    }
    errors = [row["unit"] for row in unit_rows if row["error"]]
    empty_reports = [row["unit"] for row in unit_rows if not row["report_chars"]]
    guard_failures = [
        row["unit"]
        for row in unit_rows
        if not row["guard_all_requests_low"] or not row["guard_all_models_match"]
    ]
    unknown_visible = all(row["declared_unknown"] for row in rows if row["declared_unknown"])
    result = {
        "pass_no": args.pass_no,
        "model": MODEL,
        "reasoning_effort": "low",
        "identity_source": "provider response metadata",
        "units": len(unit_rows),
        "errors": errors,
        "empty_reports": empty_reports,
        "guard_failures": guard_failures,
        "guard_calls": guard_calls,
        "guard_models_returned": sorted(guard_models),
        "guard_all_requests_low": guard_low,
        "sub_questions": len(rows),
        "mapped_sub_questions": len(rows) - len(unmapped_subqs),
        "unmapped_sub_questions": unmapped_subqs,
        "declaration_accuracy": {
            "partial": partial,
            "full": declaration_accuracy("full"),
            "none": declaration_accuracy("none"),
        },
        "confirmation_visibility_accuracy": confirmation_accuracy,
        "silent_miss_asked": silent,
        "silent_miss_count": len(silent),
        "unknown_sub_questions": unknown,
        "unknown_count": len(unknown),
        "unknown_visible": unknown_visible,
        "information_sub_questions": information,
        "information_count": len(information),
        "declaration_leak_lines": leak_lines,
        "overreach_lines": overreach_lines,
        "fact_hit": {
            "partial": hit_rate("partial"),
            "full": hit_rate("full"),
            "none": hit_rate("none"),
        },
        "evaluator_answerability_mismatches": {
            "expected_answerable_not_true": answerable_errors,
            "expected_missing_not_false": missing_errors,
        },
        "funnel": {
            "partial": funnel("partial"),
            "full": funnel("full"),
            "none": funnel("none"),
        },
        "performance": {
            "wall_sec_median": round(statistics.median(walls), 1) if walls else None,
            "wall_sec_p95": round(p95(walls), 1) if walls else None,
            "answer_coverage_sec_median": round(statistics.median(coverage_seconds), 1) if coverage_seconds else None,
            "answer_coverage_sec_p95": round(p95(coverage_seconds), 1) if coverage_seconds else None,
            "plan_coverage_sec_median": round(statistics.median(plan_seconds), 1) if plan_seconds else None,
            "plan_coverage_sec_p95": round(p95(plan_seconds), 1) if plan_seconds else None,
        },
        "cost_usd": round(sum(float(row.get("cost_usd") or 0) for row in unit_rows), 6),
        "unit_rows": unit_rows,
        "rows": rows,
    }
    result["pass"] = (
        len(unit_rows) == 12
        and not errors
        and not empty_reports
        and not guard_failures
        and guard_models == {MODEL}
        and guard_low
        and partial["pass"]
        and confirmation_accuracy["pass"]
        and not silent
        and not leak_lines
        and not overreach_lines
        and len(unknown) <= 2
        and unknown_visible
        and not unmapped_subqs
    )
    target = BASE / f"acceptance_p79{'a' if args.pass_no == 1 else 'b'}.json"
    target.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items() if key not in {"rows", "unit_rows"}}, ensure_ascii=False, indent=1))
    if not result["pass"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
