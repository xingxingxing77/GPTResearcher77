# -*- coding: utf-8 -*-
"""plan/89：用计划 88 整卷批的存档账本重新渲染声明，检查重复标签是否只去重、不丢信息。"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from gpt_researcher.context import research_context as rc  # noqa: E402
from gpt_researcher.stages.writer import _normalize_quote_text as norm  # noqa: E402

HERE = Path(__file__).resolve().parent
WORK = ROOT / "outputs" / "plan88" / "evidence_132" / "work" / "p81_v5r2_after88"
PREFIX = "P81V5R2AFTER88"
TASKS = [f"PE{i:02d}" for i in range(1, 13)]
HEADINGS = (rc.DECLARATION_HEADING, rc.ABSENCE_HEADING, rc.CONFIRMATION_HEADING)


def facet_from_dict(data: dict) -> SimpleNamespace:
    return SimpleNamespace(
        text=data.get("text", ""),
        answer_status=data.get("answer_status", "unknown"),
        slots=list(data.get("slots") or []),
        uncovered_segments=list(data.get("uncovered_segments") or []),
        facts_source=data.get("facts_source", ""),
        status="covered",
        evidence_status="covered",
        reason="",
    )


def section_lines(report: str, heading: str, end: str | None) -> list[str]:
    start = report.find(f"## {heading}")
    if start < 0:
        return []
    stop = report.find(f"## {end}", start) if end else len(report)
    block = report[start:stop if stop > 0 else len(report)]
    return [line.strip() for line in block.splitlines() if line.strip().startswith("- ")]


def labels_in(line: str) -> list[str]:
    match = re.search(r"（([^（）]*)）", line)
    if not match:
        return []
    text = match.group(1)
    if text.startswith("缺 "):
        text = text[2:]
    return [part.strip() for part in text.split("、") if part.strip()]


def quotes_part(line: str) -> str:
    return line.split("原文：", 1)[1].strip() if "原文：" in line else ""


def main() -> None:
    rows = []
    failures = []
    suppressed = kept = 0
    for task in TASKS:
        unit = WORK / f"{PREFIX}_{task}_on"
        meta = json.loads((unit / "meta.json").read_text(encoding="utf-8"))
        report = (unit / "report.md").read_text(encoding="utf-8")
        facets = [facet_from_dict(item) for item in (meta.get("task_state") or {}).get("facets") or []]
        ctx = rc.ResearchContext.__new__(rc.ResearchContext)
        ctx._state = SimpleNamespace(facets=facets, answer_coverage_measured=True)
        new_absence = rc.ResearchContext._absence_lines(ctx)
        new_confirm = rc.ResearchContext._confirmation_lines(ctx)
        entries = ctx.declaration_entries()
        new_missing = [
            (entry["text"], entry.get("marker") or rc.ResearchContext._DECLARATION_MARKERS[entry["kind"]])
            for entry in entries
            if entry["kind"] == "missing"
        ]

        old_absence = section_lines(report, rc.ABSENCE_HEADING, rc.CONFIRMATION_HEADING)
        old_confirm = section_lines(report, rc.CONFIRMATION_HEADING, None)
        old_decl = section_lines(report, rc.DECLARATION_HEADING, rc.ABSENCE_HEADING)

        checks = {"task": task, "old_absence": len(old_absence), "new_absence": len(new_absence),
                  "old_confirm": len(old_confirm), "new_confirm": len(new_confirm),
                  "old_missing": sum(1 for ln in old_decl if "报告未回答" in ln),
                  "new_missing": len(new_missing)}
        if len(old_absence) != len(new_absence) or len(old_confirm) != len(new_confirm):
            failures.append({"task": task, "reason": "line_count_changed", **checks})

        for section, old_lines, new_lines, marker in (
            ("absence", old_absence, new_absence, "资料未提供"),
            ("confirm", old_confirm, new_confirm, "公开资料尚未确认"),
        ):
            new_by_facet = {}
            for line in new_lines:
                facet_text = line.split("：", 1)[0][2:]
                new_by_facet[facet_text] = line
            for old_line in old_lines:
                facet_text = old_line.split("：", 1)[0][2:]
                new_line = new_by_facet.get(facet_text, "")
                if not new_line:
                    failures.append({"task": task, "section": section, "reason": "facet_line_missing", "facet": facet_text})
                    continue
                if quotes_part(old_line) != quotes_part(new_line):
                    failures.append({"task": task, "section": section, "reason": "quotes_changed", "facet": facet_text})
                for label in labels_in(old_line):
                    if norm(label) == norm(facet_text):
                        suppressed += 1
                        if f"（{label}）" in new_line:
                            failures.append({"task": task, "section": section, "reason": "duplicate_label_kept", "facet": facet_text})
                    else:
                        kept += 1
                        if label not in new_line:
                            failures.append({"task": task, "section": section, "reason": "informative_label_lost", "label": label})

        new_missing_by_facet = {text: marker for text, marker in new_missing}
        for old_line in old_decl:
            if "报告未回答" not in old_line:
                continue
            facet_text = old_line.split("：", 1)[0][2:]
            new_marker = new_missing_by_facet.get(facet_text, "")
            for label in labels_in(old_line):
                if norm(label) == norm(facet_text):
                    suppressed += 1
                    if f"（缺 {label}）" in new_marker:
                        failures.append({"task": task, "section": "missing", "reason": "duplicate_label_kept", "facet": facet_text})
                else:
                    kept += 1
                    if label not in new_marker:
                        failures.append({"task": task, "section": "missing", "reason": "informative_label_lost", "label": label})
        rows.append(checks)

    result = {
        "units": len(rows),
        "suppressed_duplicate_labels": suppressed,
        "kept_informative_labels": kept,
        "checks": rows,
        "failures": failures,
        "pass": not failures,
    }
    (HERE / "rerender_check.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k not in ("checks", "failures")}, ensure_ascii=False, indent=1))
    if failures:
        print(json.dumps(failures[:10], ensure_ascii=False, indent=1))
    raise SystemExit(0 if result["pass"] else 1)


if __name__ == "__main__":
    main()
