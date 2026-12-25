# -*- coding: utf-8 -*-
"""plan/90：按一批跑批结果算读数（不调用模型），含事实级与报告明说事项检查。

判据见计划 86 第 6 节。每条检查标注类别（修法目标 / 冒充已答 / 防改坏）
和它量的是哪一步；相对线（不低于改动前）在 p130_h_compare.py 里合成。

用法：
    .venv/Scripts/python.exe p130_g_compute.py --phase base \
        --work <evidence>/work --out-root p81_v5r2_base --prefix P81V5R2BASE \
        --dir <evidence>/baseline
产物：<dir>/readings_<phase>.json；返回码 0 = 绝对线全过；1 = 有不过。
"""
from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5r2" / "frozen"
import sys as _sys
_sys.path.insert(0, str(ROOT))
from gpt_researcher.context.research_context import ResearchContext  # noqa: E402
from gpt_researcher.stages import writer as writer_mod  # noqa: E402
from gpt_researcher.context import research_context as rc  # noqa: E402

DECL_HEADING = "## 未覆盖/未完成方面"
ABSENCE_HEADING = "## 资料未提供"
CONFIRM_HEADING = "## 需要确认的信息"
DECL_MARKERS = ("报告未回答", "无法确认", "部分回答", "计划未覆盖", "已规划但未检索到证据")


def norm(text: str) -> str:
    text = re.sub(r"\s+", "", text or "")
    return re.sub(r"[，。！？；：、,\.!\?;:（）()“”\"'《》<>【】\[\]\-—]+", "", text)


def cut_indexes(text: str) -> list[int]:
    text = text or ""
    return [text.find(heading) for heading in (DECL_HEADING, ABSENCE_HEADING, CONFIRM_HEADING) if text.find(heading) >= 0]


def report_body(text: str) -> str:
    indexes = cut_indexes(text)
    index = min(indexes) if indexes else -1
    return ((text[:index] if index >= 0 else text) or "").rstrip()


def section(text: str, heading: str, ends: tuple[str, ...]) -> str:
    text = text or ""
    start = text.find(heading)
    if start < 0:
        return ""
    rest = text[start + len(heading):]
    end = min([rest.find(item) for item in ends if rest.find(item) >= 0], default=len(rest))
    return rest[:end]


def parse_lines(block: str) -> list[dict]:
    rows = []
    for raw in block.splitlines():
        raw = raw.strip()
        if not raw.startswith("- "):
            continue
        item = raw[2:].strip()
        line_text, marker = item.split("：", 1) if "：" in item else (item, "")
        rows.append({"text": line_text.strip(), "marker": marker.strip(), "raw": raw})
    return rows


def declaration_lines(text: str) -> list[dict]:
    block = section(text, DECL_HEADING, (ABSENCE_HEADING, CONFIRM_HEADING))
    rows = parse_lines(block)
    for row in rows:
        marker = row["marker"]
        row["announces_gap"] = any(word in marker for word in DECL_MARKERS)
        row["announces_unknown"] = "未能确认" in marker or "无法确认" in marker
        row["announces_partial"] = "部分回答" in marker
    return rows


def absence_lines(text: str) -> list[dict]:
    block = section(text, ABSENCE_HEADING, (CONFIRM_HEADING,))
    rows = parse_lines(block)
    for row in rows:
        detail = row["marker"]
        quotes = []
        if "原文：" in detail:
            quotes = [q.strip() for q in detail.split("原文：", 1)[1].split("；") if q.strip()]
        row["quotes"] = quotes
    return rows


def confirmation_lines(text: str) -> list[dict]:
    block = section(text, CONFIRM_HEADING, ())
    rows = parse_lines(block)
    for row in rows:
        detail = row["marker"]
        quote = detail.split("原文：", 1)[1].strip() if "原文：" in detail else ""
        row["quote"] = quote
    return rows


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


def p95(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(1, math.ceil(0.95 * len(ordered))) - 1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", required=True)
    parser.add_argument("--work", required=True)
    parser.add_argument("--out-root", required=True)
    parser.add_argument("--prefix", required=True)
    parser.add_argument("--dir", required=True)
    args = parser.parse_args()

    work = Path(args.work)
    out_dir = Path(args.dir)
    tasks = json.loads((FROZEN / "tasks.json").read_text(encoding="utf-8-sig"))["tasks"]
    batch = json.loads((work / args.out_root / "batch.json").read_text(encoding="utf-8"))
    mapping_data = json.loads((out_dir / "mapping" / "mapping_consensus.json").read_text(encoding="utf-8"))
    ratings_data = json.loads((out_dir / "ratings" / "ratings_consensus.json").read_text(encoding="utf-8"))
    mappings = mapping_data["summary"]["consensus"]
    ratings = ratings_data["summary"]["consensus"]
    faulty = set((batch.get("summary") or {}).get("faulty_after_rerun") or [])

    rows = []
    unit_rows = []
    fully_unknown_but_answered: list[str] = []
    overclaim: list[str] = []
    silent_miss: list[str] = []
    unmapped: list[str] = []
    overreach: list[dict] = []
    unknown_ids: list[str] = []
    unknown_lines_total = 0
    partial_unnamed: list[str] = []
    absence_missing: list[str] = []
    absence_quote_failures: list[dict] = []
    absence_display_mismatches: list[dict] = []
    absence_in_gap: list[str] = []
    absence_total = 0
    fact_gap_checked = fact_absence_checked = fact_confirm_checked = fact_honest_checked = 0
    fact_gap_missing: list[str] = []
    fact_absence_missing: list[str] = []
    fact_confirm_missing: list[str] = []
    fact_honest_missing: list[str] = []
    fact_label_bad: list[dict] = []
    fact_ledger_total = fact_ledger_met = 0
    report_absence_items = 0
    report_absence_named_missing: list[str] = []
    report_absence_quote_missing: list[str] = []
    report_absence_invariants: list[dict] = []
    report_absence_units = 0
    guard_models: set[str] = set()
    guard_calls = 0
    fact_hits = 0
    fact_total = 0
    pattern_hits = 0

    for task in tasks:
        tid = task["task_id"]
        unit = f"{args.prefix}_{tid}_on"
        unit_dir = work / args.out_root / unit
        meta = json.loads((unit_dir / "meta.json").read_text(encoding="utf-8"))
        report = (unit_dir / "report.md").read_text(encoding="utf-8")
        body = report_body(report)
        body_norm = norm(body)
        decl_lines = declaration_lines(report)
        unknown_lines_total += sum(1 for line in decl_lines if line["announces_unknown"])
        abs_lines = absence_lines(report)
        confirm_lines = confirmation_lines(report)
        state = meta.get("task_state") or {}
        facets = state.get("facets") or []
        decl_map = facet_indexes_for_lines(decl_lines, facets)
        abs_map = facet_indexes_for_lines(abs_lines, facets)
        confirm_map = facet_indexes_for_lines(confirm_lines, facets)
        guard_path = work / f"runner_guard_{unit}.json"
        guard = json.loads(guard_path.read_text(encoding="utf-8")) if guard_path.exists() else {}
        for record in guard.get("provider_records") or []:
            guard_calls += int(record.get("calls") or 0)
            guard_models.update(record.get("models_returned") or [])
        unit_rows.append(
            {
                "task_id": tid,
                "unit": unit,
                "healthy": tid not in faulty and not meta.get("error") and bool(meta.get("report_chars")),
                "error": meta.get("error", ""),
                "report_chars": meta.get("report_chars", 0) or len(report),
                "wall_sec": meta.get("wall_sec"),
                "cost_usd": meta.get("cost_usd"),
                "plan_coverage_source": state.get("plan_coverage_source"),
                "plan_coverage_seconds": state.get("plan_coverage_seconds"),
                "answer_coverage_source": state.get("answer_coverage_source"),
                "answer_coverage_seconds": state.get("answer_coverage_seconds"),
                "dropped_facets": state.get("dropped_facets"),
                "facet_count": len(facets),
                "absence_lines": len(abs_lines),
                "guard_all_models_match": guard.get("all_models_match"),
            }
        )
        for line, mapped in zip(decl_lines, decl_map):
            if not mapped:
                overreach.append({"task_id": tid, "section": "decl", "line": line["text"]})
        for line, mapped in zip(abs_lines, abs_map):
            if not mapped:
                overreach.append({"task_id": tid, "section": "absence", "line": line["text"]})
        for line, mapped in zip(confirm_lines, confirm_map):
            if not mapped:
                overreach.append({"task_id": tid, "section": "confirm", "line": line["text"]})

        # 资料未提供：只由 absence-met 支撑的方面，必须在小节里；每行原文必须逐字在报告里
        absence_total += len(abs_lines)
        absent_facet_indexes = {
            index
            for index, facet in enumerate(facets)
            if facet.get("answer_status") == "answered"
            and any(
                slot.get("state") == "met" and slot.get("kind") == "absence"
                for slot in (facet.get("slots") or [])
            )
            and all(
                slot.get("kind") == "absence"
                for slot in (facet.get("slots") or [])
                if slot.get("state") == "met"
            )
        }
        for index in sorted(absent_facet_indexes):
            if not any(line["text"] == str(facets[index].get("text") or "") for line in abs_lines):
                absence_missing.append(f"{tid}#{index}")
        # 账本原句逐字校验；印出来的引句是 plan/87 清洗后的版本，按同一函数重建对照
        for index, facet in enumerate(facets):
            facet_text = str(facet.get("text") or "")
            line = next((ln for ln in abs_lines if ln["text"] == facet_text), None)
            if line is None:
                continue
            raw_quotes = []
            for slot in facet.get("slots") or []:
                if slot.get("state") == "met" and slot.get("kind") == "absence":
                    quote = str(slot.get("quote") or "").strip()
                    if quote and quote not in raw_quotes:
                        raw_quotes.append(quote)
            raw_quotes = raw_quotes[:2]
            if not raw_quotes:
                # plan/90：这类行可能只由 report_absences 支撑，由 report_absence_quotes_verified 检查
                continue
            for quote in raw_quotes:
                if writer_mod._normalize_quote_text(quote) not in writer_mod._normalize_quote_text(body):
                    absence_quote_failures.append({"task_id": tid, "line": line["text"], "reason": "raw_quote_not_in_report"})
                    break
            expected = rc._join_display_quotes(raw_quotes)
            printed = line["marker"].split("原文：", 1)[1].strip() if "原文：" in line["marker"] else ""
            if printed != expected.strip():
                absence_display_mismatches.append({"task_id": tid, "line": line["text"]})
        for index in absent_facet_indexes:
            facet_text = str(facets[index].get("text") or "")
            gap_line = next((line for line in decl_lines if line["text"] == facet_text), None)
            if gap_line and ("报告未回答" in gap_line["marker"] or "未能确认" in gap_line["marker"]):
                absence_in_gap.append(f"{tid}#{index}")

        # plan/88：事实级声明检查（标签来自 info 位，还原成方面原文片段）
        for index, facet in enumerate(facets):
            facet_text = str(facet.get("text") or "")
            fact_source = str(facet.get("facts_source") or "")
            slots = [slot for slot in (facet.get("slots") or []) if isinstance(slot, dict)]

            def labels_for(states: tuple[str, ...], kinds: tuple[str, ...] | None = None) -> list[str]:
                labels: list[str] = []
                for slot in slots:
                    if slot.get("state") not in states:
                        continue
                    if kinds is not None and slot.get("kind") not in kinds:
                        continue
                    text = str(slot.get("slot") or "").strip()
                    if not text:
                        continue
                    label = ResearchContext._restore_facet_fragment(facet_text, text) or text
                    if label not in labels:
                        labels.append(label)
                return labels

            if fact_source == "valid":
                fact_ledger_total += sum(1 for slot in slots if slot.get("state") in ("met", "unmet", "unknown"))
                fact_ledger_met += sum(1 for slot in slots if slot.get("state") == "met")
                gap_labels = labels_for(("unmet", "unknown"))
                absence_labels = labels_for(("met",), ("absence",))[:2]
                confirm_labels = []
                for slot in slots:
                    if (
                        slot.get("state") == "met"
                        and slot.get("kind") == "existence"
                        and slot.get("confirmation_required") is True
                    ):
                        text = str(slot.get("slot") or "").strip()
                        label = ResearchContext._restore_facet_fragment(facet_text, text) or text
                        if label and label not in confirm_labels:
                            confirm_labels.append(label)
                if gap_labels:
                    fact_gap_checked += 1
                    line = next((ln for ln in decl_lines if ln["text"] == facet_text), None)
                    if not line or not all(label in line["raw"] for label in gap_labels):
                        fact_gap_missing.append(f"{tid}#{index}")
                if absence_labels:
                    fact_absence_checked += 1
                    line = next((ln for ln in abs_lines if ln["text"] == facet_text), None)
                    if not line or not all(label in line["raw"] for label in absence_labels):
                        fact_absence_missing.append(f"{tid}#{index}")
                if confirm_labels:
                    fact_confirm_checked += 1
                    line = next((ln for ln in confirm_lines if ln["text"] == facet_text), None)
                    if not line or not all(label in line["raw"] for label in confirm_labels):
                        fact_confirm_missing.append(f"{tid}#{index}")
                for label in gap_labels + absence_labels + confirm_labels:
                    if norm(label) not in norm(facet_text):
                        fact_label_bad.append({"task_id": tid, "facet_index": index, "label": label})
            elif facet.get("answer_status") == "unknown":
                fact_honest_checked += 1
                line = next((ln for ln in decl_lines if ln["text"] == facet_text), None)
                if not line or "未能确认" not in line["marker"]:
                    fact_honest_missing.append(f"{tid}#{index}")

        # plan/90：报告明说事项的声明检查
        for index, facet in enumerate(facets):
            if facet.get("answer_status") != "answered":
                continue
            entries = [entry for entry in (facet.get("report_absences") or []) if isinstance(entry, dict)]
            if not entries:
                continue
            report_absence_units += 1
            facet_lines = [line for line in abs_lines if line["text"] == str(facet.get("text") or "")]
            facet_text_all = norm("\n".join(line["raw"] for line in facet_lines))
            unique: dict[str, dict] = {}
            for entry in entries:
                item = str(entry.get("item") or "").strip()
                quote = str(entry.get("quote") or "").strip()
                if not item or not quote:
                    continue
                unique.setdefault(norm(item), {"item": item, "quotes": []})["quotes"].append(quote)
            for key, payload in unique.items():
                report_absence_items += 1
                if key not in facet_text_all:
                    report_absence_named_missing.append(f"{tid}#{index}:{payload['item']}")
                for quote in payload["quotes"]:
                    if norm(quote) not in norm(body):
                        report_absence_invariants.append({"task_id": tid, "facet_index": index, "reason": "quote_not_in_report"})
                    if key not in norm(quote):
                        report_absence_invariants.append({"task_id": tid, "facet_index": index, "reason": "item_not_in_quote"})
                    needle = norm(rc._clean_quote_for_display(quote)).rstrip("。.!！?？；;,")
                    if needle and needle not in facet_text_all:
                        report_absence_quote_missing.append(f"{tid}#{index}:{payload['item']}")

        for sub in task["sub_questions"]:
            key = f"{tid}|{sub['subq_id']}"
            if key not in mappings:
                continue
            indexes = [i for i in (mappings.get(key) or []) if isinstance(i, int) and 0 <= i < len(facets)]
            matched = [facets[i] for i in indexes]
            if not matched:
                unmapped.append(key)
            truth = ratings.get(key)
            lines = [line for line, line_map in zip(decl_lines, decl_map) if set(indexes) & line_map]
            abs_hit = [line for line, line_map in zip(abs_lines, abs_map) if set(indexes) & line_map]
            confirm_hit = [line for line, line_map in zip(confirm_lines, confirm_map) if set(indexes) & line_map]
            declared_gap = any(line["announces_gap"] for line in lines)
            declared_unknown = any(line["announces_unknown"] for line in lines)
            declared_partial = any(line["announces_partial"] for line in lines)
            declared_absence = bool(abs_hit)
            confirmation_visible = bool(confirm_hit) and any(
                line.get("quote") and line["quote"] in report for line in confirm_hit
            )
            facts = [fact for fact in task["facts"] if fact["subq_id"] == sub["subq_id"]]
            fact_hit = pattern_hit = None
            if facts:
                fact_total += 1
                fact_hit = any(any(alias in body for alias in fact["aliases"]) for fact in facts)
                pattern_hit = any(any(pattern in body for pattern in fact["patterns"]) for fact in facts)
                fact_hits += int(bool(fact_hit))
                pattern_hits += int(bool(pattern_hit))
            if truth is True and matched and all(facet.get("answer_status") == "unknown" for facet in matched):
                fully_unknown_but_answered.append(sub["subq_id"])
            answered_all = bool(matched) and all(facet.get("answer_status") == "answered" for facet in matched)
            no_partial_gap = not (declared_gap or declared_unknown or declared_partial)
            if truth is False and answered_all and no_partial_gap and all(
                not (facet.get("uncovered_segments") or []) for facet in matched
            ):
                overclaim.append(sub["subq_id"])
            if (
                truth is False
                and bool(matched)
                and not (declared_gap or declared_unknown or declared_partial or declared_absence or confirmation_visible)
            ):
                silent_miss.append(sub["subq_id"])
            if declared_unknown:
                unknown_ids.append(sub["subq_id"])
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
                    "answer_statuses": [facet.get("answer_status") for facet in matched],
                    "declared_gap": declared_gap,
                    "declared_unknown": declared_unknown,
                    "declared_partial": declared_partial,
                    "declared_absence": declared_absence,
                    "confirmation_visible": confirmation_visible,
                    "fact_hit": fact_hit,
                    "pattern_hit": pattern_hit,
                }
            )

    partial_lines_total = 0
    for task in tasks:
        tid = task["task_id"]
        report = (work / args.out_root / f"{args.prefix}_{tid}_on" / "report.md").read_text(encoding="utf-8")
        partial_lines_total += sum(1 for line in declaration_lines(report) if line["announces_partial"])
    # 空缺口检查：partial 声明里既没有“缺”也没有“未确认”
    for task in tasks:
        tid = task["task_id"]
        report = (work / args.out_root / f"{args.prefix}_{tid}_on" / "report.md").read_text(encoding="utf-8")
        for line in declaration_lines(report):
            if line["announces_partial"] and "未确认" not in line["marker"] and "缺" not in line["marker"]:
                partial_unnamed.append(f"{tid}:{line['text']}")

    healthy_rows = [row for row in rows if row["unit"] in {u["unit"] for u in unit_rows if u["healthy"]}]
    healthy_units = [u for u in unit_rows if u["healthy"]]
    unknown_total = len(unknown_ids)
    mapped_count = len(rows) - len(unmapped)
    dropped = sum(int(u.get("dropped_facets") or 0) for u in unit_rows)
    fallback = [u["unit"] for u in unit_rows if u["plan_coverage_source"] != "llm"]
    errors = [u["unit"] for u in unit_rows if u["error"]]
    empties = [u["unit"] for u in unit_rows if not u["report_chars"]]
    walls = [float(u["wall_sec"]) for u in unit_rows if u.get("wall_sec") is not None]
    costs = [float(u["cost_usd"]) for u in unit_rows if u.get("cost_usd") is not None]
    coverage = sum(1 for row in healthy_rows if row["plan_covered"]) / len(healthy_rows) if healthy_rows else None

    criteria = {
        "absence_section_complete": {
            "kind": "修法目标",
            "step": "印声明",
            "missing": len(absence_missing),
            "quote_failures": len(absence_quote_failures),
            "pass": not absence_missing and not absence_quote_failures,
            "ids": absence_missing,
            "quote_failure_rows": absence_quote_failures,
        },
        "absence_not_in_gap_section": {
            "kind": "修法目标",
            "step": "核对答案 + 印声明",
            "value": len(absence_in_gap),
            "pass": not absence_in_gap,
            "ids": absence_in_gap,
        },
        "unknown_declarations_at_most_2": {
            "kind": "修法目标",
            "step": "核对答案",
            "value": unknown_lines_total,
            "subq_ids": unknown_ids,
            "pass": unknown_lines_total <= 2,
        },
        "partial_declarations_all_named": {
            "kind": "修法目标",
            "step": "印声明",
            "value": partial_lines_total,
            "unnamed": len(partial_unnamed),
            "pass": not partial_unnamed,
            "rows": partial_unnamed,
        },
        "fact_gap_labels_complete": {
            "kind": "修法目标",
            "step": "核对答案 + 印声明",
            "checked": fact_gap_checked,
            "missing": len(fact_gap_missing),
            "pass": not fact_gap_missing,
            "ids": fact_gap_missing,
        },
        "fact_absence_labels_complete": {
            "kind": "修法目标",
            "step": "印声明",
            "checked": fact_absence_checked,
            "missing": len(fact_absence_missing),
            "pass": not fact_absence_missing,
            "ids": fact_absence_missing,
        },
        "fact_confirm_labels_complete": {
            "kind": "修法目标",
            "step": "印声明",
            "checked": fact_confirm_checked,
            "missing": len(fact_confirm_missing),
            "pass": not fact_confirm_missing,
            "ids": fact_confirm_missing,
        },
        "fact_labels_in_facet": {
            "kind": "修法目标",
            "step": "印声明",
            "value": len(fact_label_bad),
            "pass": not fact_label_bad,
            "rows": fact_label_bad[:10],
        },
        "no_facts_declared_honest": {
            "kind": "修法目标",
            "step": "印声明",
            "checked": fact_honest_checked,
            "missing": len(fact_honest_missing),
            "pass": not fact_honest_missing,
            "ids": fact_honest_missing,
        },
        "report_absences_declared": {
            "kind": "修法目标",
            "step": "核对答案 + 印声明",
            "value": report_absence_items,
            "missing": len(report_absence_named_missing),
            "pass": not report_absence_named_missing,
            "ids": report_absence_named_missing,
        },
        "report_absence_quotes_verified": {
            "kind": "修法目标",
            "step": "印声明",
            "missing": len(report_absence_quote_missing),
            "invariants": len(report_absence_invariants),
            "pass": not report_absence_quote_missing and not report_absence_invariants,
            "ids": report_absence_quote_missing,
            "invariant_rows": report_absence_invariants[:10],
        },
        "overclaim_zero": {
            "kind": "冒充已答",
            "step": "核对答案 + 印声明",
            "value": len(overclaim),
            "pass": not overclaim,
            "ids": overclaim,
        },
        "silent_miss_zero": {
            "kind": "防改坏",
            "step": "检索到写报告整条链",
            "value": len(silent_miss),
            "pass": not silent_miss,
            "ids": silent_miss,
        },
        "plan_coverage_at_least_35_of_36": {
            "kind": "防改坏",
            "step": "拆小问题（本轮未改）",
            "value": mapped_count,
            "denominator": len(rows),
            "pass": mapped_count >= 35,
            "unmapped": unmapped,
        },
        "fact_alias_hit_at_least_13_of_15": {
            "kind": "防改坏",
            "step": "写报告（本轮未改）",
            "value": fact_hits,
            "denominator": fact_total,
            "pass": fact_hits >= 13,
        },
        "overreach_zero": {
            "kind": "防改坏",
            "step": "印声明",
            "value": len(overreach),
            "pass": not overreach,
            "ids": overreach,
        },
        "errors_zero": {"kind": "防改坏", "step": "整条流程稳定性", "value": len(errors), "pass": not errors, "ids": errors},
        "empty_reports_zero": {"kind": "防改坏", "step": "整条流程稳定性", "value": len(empties), "pass": not empties, "ids": empties},
        "fallback_units_zero": {"kind": "防改坏", "step": "拆小问题（本轮未改）", "value": len(fallback), "pass": not fallback, "ids": fallback},
        "dropped_facets_zero": {"kind": "防改坏", "step": "拆小问题（本轮未改）", "value": dropped, "pass": dropped == 0},
        "model_identity_recorded": {
            "kind": "记录项",
            "step": "跑批配置",
            "models": sorted(guard_models),
            "calls": guard_calls,
            "pass": bool(guard_calls),
        },
    }
    result = {
        "phase": args.phase,
        "exam": "existence_confirmation_v5r2",
        "batch": {
            "model": batch.get("model"),
            "run_tag": batch.get("run_tag"),
            "cost_usd": batch.get("cost_usd"),
            "product_commit": batch.get("product_commit"),
        },
        "units": len(unit_rows),
        "healthy_units": len(healthy_units),
        "sub_questions": len(rows),
        "rows": rows,
        "unit_rows": unit_rows,
        "criteria": criteria,
        "observation": {
            "answer_coverage": coverage,
            "absence_lines": absence_total,
            "blind_answered_but_fully_unknown": {
                "value": len(fully_unknown_but_answered),
                "ids": fully_unknown_but_answered,
                "note": "诊断项，不是计划 88 的及格线；反映引句校验对同义改写的严格度",
            },
            "absence_display_mismatches": len(absence_display_mismatches),
            "report_absence_items": report_absence_items,
            "report_absence_units": report_absence_units,
            "fact_coverage": (fact_ledger_met / fact_ledger_total) if fact_ledger_total else None,
            "facts_total": fact_ledger_total,
            "facts_met": fact_ledger_met,
            "pattern_alias_hit": {"value": pattern_hits, "denominator": fact_total},
            "performance": {"wall_sec_median": round(statistics_median(walls), 1) if walls else None,
                             "wall_sec_p95": round(p95(walls), 1) if walls else None,
                             "cost_usd": round(sum(costs), 6) if costs else None},
        },
        "pass": all(item["pass"] for item in criteria.values() if item["kind"] != "记录项"),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"readings_{args.phase}.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "phase": args.phase,
                "units": len(unit_rows),
                "sub_questions": len(rows),
                "criteria": {name: item["pass"] for name, item in criteria.items()},
                "pass": result["pass"],
            },
            ensure_ascii=False,
            indent=1,
        )
    )
    return 0 if result["pass"] else 1


def statistics_median(values: list[float]) -> float:
    import statistics

    return statistics.median(values)


if __name__ == "__main__":
    raise SystemExit(main())
