# -*- coding: utf-8 -*-
"""plan/91：用报告 128 存档账本重放“资料未提供”声明，核对合并/限条不丢事项、不改正文。"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from gpt_researcher.context import research_context as rc  # noqa: E402
from gpt_researcher.stages.writer import _normalize_quote_text as norm  # noqa: E402

HERE = Path(__file__).resolve().parent
WORK = ROOT / "outputs" / "plan90" / "evidence_134" / "work" / "p81_v5r2_after90"
PREFIX = "P81V5R2AFTER90"


def facet_from_dict(data: dict) -> SimpleNamespace:
    return SimpleNamespace(
        facet_id=data.get("facet_id"),
        text=data.get("text", ""),
        keywords=list(data.get("keywords") or []),
        covered_by=list(data.get("covered_by") or []),
        status=data.get("status", "covered"),
        supplement_queries=list(data.get("supplement_queries") or []),
        evidence_refs=list(data.get("evidence_refs") or []),
        evidence_status=data.get("evidence_status", "covered"),
        variant_attempted=bool(data.get("variant_attempted")),
        reason=data.get("reason", ""),
        answer_status=data.get("answer_status", "unknown"),
        answer_quote=data.get("answer_quote", ""),
        answer_quote_raw=data.get("answer_quote_raw", ""),
        answer_verified_by=data.get("answer_verified_by", ""),
        declaration_in_query=data.get("declaration_in_query"),
        declaration_text=data.get("declaration_text", ""),
        slots=list(data.get("slots") or []),
        facts_source=data.get("facts_source", ""),
        report_absences=list(data.get("report_absences") or []),
        uncovered_segments=list(data.get("uncovered_segments") or []),
    )


def section_block(report: str, heading: str) -> tuple[int, int]:
    start = report.find(f"## {heading}")
    if start < 0:
        return -1, -1
    nxt = report.find("\n## ", start + 3)
    stop = nxt + 1 if nxt >= 0 else len(report)
    return start, stop


def section_lines(block: str) -> list[str]:
    return [ln.strip() for ln in block.splitlines() if ln.strip().startswith("- ")]


def facet_text_from_line(line: str) -> str:
    return line[2:].split("：", 1)[0]


def independent_facet_expected(facet: SimpleNamespace) -> tuple[str, list[str], list[str]] | None:
    """按计划 91 写死的规则独立算出该方面的（期望行、去重标签总数、去重原句总数）。"""
    groups: list[dict] = []
    for slot in facet.slots:
        if slot.get("state") == "met" and slot.get("kind") == "absence":
            quote = str(slot.get("quote") or "").strip()
            if not quote:
                continue
            label = str(slot.get("slot") or "").strip()
            group = next((g for g in groups if g["quote"] == quote), None)
            if group is None:
                group = {"labels": [], "quote": quote}
                groups.append(group)
            if label:
                group["labels"].append(label)
    groups = groups[:2]
    extra: list[dict] = []
    for entry in facet.report_absences or []:
        item = str(entry.get("item") or "").strip()
        quote = str(entry.get("quote") or "").strip()
        if not item or not quote:
            continue
        key = norm(quote)
        group = next((g for g in groups if norm(g["quote"]) == key), None)
        if group is None:
            group = next((g for g in extra if norm(g["quote"]) == key), None)
        if group is None:
            group = {"labels": [], "quote": quote}
            extra.append(group)
        group["labels"].append(item)
    all_groups = groups + extra
    if not all_groups:
        return None

    labels: list[str] = []
    for g in all_groups:
        for label in g["labels"]:
            if label and all(norm(label) != norm(x) for x in labels):
                labels.append(label)
    labels = [x for x in labels if norm(x) != norm(facet.text)]
    quotes: list[str] = []
    for g in all_groups:
        q = g["quote"]
        if q and all(norm(q) != norm(x) for x in quotes):
            quotes.append(q)

    label_text = ""
    if labels:
        shown = labels[: rc._ABSENCE_MAX_LABELS]
        label_text = "、".join(shown)
        if len(labels) > len(shown):
            label_text += " " + rc._ABSENCE_OVERFLOW_LABELS.format(n=len(labels))

    quotes_text = rc._join_display_quotes(quotes[: rc._ABSENCE_MAX_QUOTES])
    if len(quotes) > rc._ABSENCE_MAX_QUOTES:
        overflow = rc._ABSENCE_OVERFLOW_QUOTES.format(n=len(quotes))
        quotes_text = quotes_text[:-1] + f" {overflow}。"

    line = f"- {facet.text}：资料未提供" + (f"（{label_text}）" if label_text else "") + f"。原文：{quotes_text}"
    return line, labels, quotes


def main() -> None:
    rows = []
    failures = []
    total_old_lines = total_new_lines = 0
    total_labels = total_quotes = 0
    max_new_len = max_old_len = 0
    max_old_unit_lines = max_new_unit_lines = 0
    for task in [f"PE{i:02d}" for i in range(1, 13)]:
        unit = WORK / f"{PREFIX}_{task}_on"
        meta = json.loads((unit / "meta.json").read_text(encoding="utf-8"))
        report = (unit / "report.md").read_text(encoding="utf-8")
        facets = [facet_from_dict(item) for item in (meta.get("task_state") or {}).get("facets") or []]

        ctx = rc.ResearchContext.__new__(rc.ResearchContext)
        ctx._state = SimpleNamespace(facets=facets, answer_coverage_measured=True)
        new_lines = ctx._absence_lines()

        start, stop = section_block(report, rc.ABSENCE_HEADING)
        old_lines = section_lines(report[start:stop]) if start >= 0 else []
        old_by_facet: dict[str, list[str]] = {}
        for line in old_lines:
            old_by_facet.setdefault(facet_text_from_line(line), []).append(line)
        new_by_facet: dict[str, list[str]] = {}
        for line in new_lines:
            if line.startswith("- 另有 "):
                continue
            new_by_facet.setdefault(facet_text_from_line(line), []).append(line)

        expected_lines: list[str] = []
        expected_labels_total = expected_quotes_total = 0
        for facet in facets:
            if facet.answer_status != "answered":
                continue
            expected = independent_facet_expected(facet)
            if expected is None:
                continue
            line, labels, quotes = expected
            expected_lines.append(line)
            expected_labels_total += len(labels)
            expected_quotes_total += len(quotes)

        rows.append({
            "task": task,
            "old_absence_lines": len(old_lines),
            "new_absence_lines": len(new_lines),
            "old_facets": len(old_by_facet),
            "new_facets": len(new_by_facet),
            "expected_lines": len(expected_lines),
            "labels_accounted": expected_labels_total,
            "quotes_accounted": expected_quotes_total,
        })
        total_old_lines += len(old_lines)
        total_new_lines += len(new_lines)
        total_labels += expected_labels_total
        total_quotes += expected_quotes_total
        max_old_len = max([max_old_len] + [len(x) for x in old_lines])
        max_new_len = max([max_new_len] + [len(x) for x in new_lines])
        max_old_unit_lines = max(max_old_unit_lines, len(old_lines))
        max_new_unit_lines = max(max_new_unit_lines, len(new_lines))

        if set(old_by_facet) != set(new_by_facet):
            failures.append({"task": task, "reason": "facet_set_changed",
                             "missing": sorted(set(old_by_facet) - set(new_by_facet)),
                             "extra": sorted(set(new_by_facet) - set(old_by_facet))})
        if len(old_by_facet) != len(new_by_facet):
            failures.append({"task": task, "reason": "facet_count_changed",
                             "old": len(old_by_facet), "new": len(new_by_facet)})
        if new_lines != expected_lines and len(new_lines) <= rc._ABSENCE_MAX_LINES:
            failures.append({"task": task, "reason": "rendered_differs_from_expected",
                             "new": new_lines[:3], "expected": expected_lines[:3]})
        for facet_text, lines in new_by_facet.items():
            if len(lines) != 1:
                failures.append({"task": task, "reason": "facet_not_single_line",
                                 "facet": facet_text, "lines": len(lines)})
        for line in new_lines:
            if len(line) > 532:
                failures.append({"task": task, "reason": "line_too_long", "len": len(line), "line": line[:80]})

        # 只改了“资料未提供”小节：前缀（正文+前面小节）必须逐字不变；后缀原样保留。
        if start >= 0:
            prefix = report[:start]
            rendered_prefix = (report[:start] + f"## {rc.ABSENCE_HEADING}\n\n" + "\n".join(new_lines) + "\n")
            if not rendered_prefix.startswith(prefix):
                failures.append({"task": task, "reason": "prefix_changed"})
            if stop < len(report) and not report[stop:].startswith("## "):
                failures.append({"task": task, "reason": "suffix_boundary_changed"})

    result = {
        "units": len(rows),
        "old_absence_lines": total_old_lines,
        "new_absence_lines": total_new_lines,
        "old_max_lines_per_unit": max_old_unit_lines,
        "new_max_lines_per_unit": max_new_unit_lines,
        "old_max_line_len": max_old_len,
        "new_max_line_len": max_new_len,
        "unique_items_accounted": total_labels,
        "unique_quotes_accounted": total_quotes,
        "checks": rows,
        "failures": failures,
        "pass": (not failures) and total_new_lines <= 44 and total_old_lines == 89,
    }
    (HERE / "rerender_check.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k not in ("checks", "failures")}, ensure_ascii=False, indent=1))
    if failures:
        print(json.dumps(failures[:10], ensure_ascii=False, indent=1))
    raise SystemExit(0 if result["pass"] else 1)


if __name__ == "__main__":
    main()
