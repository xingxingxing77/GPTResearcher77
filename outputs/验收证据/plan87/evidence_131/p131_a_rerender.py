# -*- coding: utf-8 -*-
"""plan/87：用改动后批 12 篇存档报告里已印出的引句，检查展示清洗规则。

说明：存档 meta.json 不保存 slot 明细，无法从账本重建“该印哪几句”；因此这里直接取
报告里已经印出的引句（这些就是真实数据）做清洗检查。拼接成行、退回原句等集成行为
由单测覆盖（tests/memory/test_working_memory_answer_coverage.py 的 plan/87 一组）。

不调模型、不重跑研究。
"""
from __future__ import annotations

import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from gpt_researcher.context import research_context as rc  # noqa: E402

HERE = Path(__file__).resolve().parent
WORK = ROOT / "outputs" / "plan86" / "evidence_130" / "work" / "p81_v5r2_after"
TASKS = [f"PE{i:02d}" for i in range(1, 13)]
PREFIX = "P81V5R2AFTER"
BAD_MARKERS = re.compile(r"[*_`>#]|]\(http")


def is_subsequence(needle: str, haystack: str) -> bool:
    iterator = iter(haystack)
    return all(char in iterator for char in needle if not char.isspace())


def section_lines(report: str, heading: str, end: str | None) -> list[str]:
    start = report.find(heading)
    if start < 0:
        return []
    stop = report.find(end, start) if end else len(report)
    block = report[start:stop if stop > 0 else len(report)]
    return [line.strip() for line in block.splitlines() if line.strip().startswith("- ")]


def main() -> None:
    rows = []
    lengths = []
    failures = []
    absence_total = confirm_total = 0
    for task in TASKS:
        unit = WORK / f"{PREFIX}_{task}_on"
        report = (unit / "report.md").read_text(encoding="utf-8")
        for kind, heading, end in (
            ("absence", rc.ABSENCE_HEADING, rc.CONFIRMATION_HEADING),
            ("confirm", rc.CONFIRMATION_HEADING, None),
        ):
            lines = section_lines(report, heading, end)
            if kind == "absence":
                absence_total += len(lines)
            else:
                confirm_total += len(lines)
            for line in lines:
                if "原文：" not in line:
                    failures.append({"task": task, "kind": kind, "reason": "no_quote"})
                    continue
                raw = line.split("原文：", 1)[1].strip()
                cleaned = rc._clean_quote_for_display(raw)
                if not cleaned:
                    failures.append({"task": task, "kind": kind, "reason": "empty_after_clean"})
                if BAD_MARKERS.search(cleaned):
                    failures.append({"task": task, "kind": kind, "reason": "markup_left", "line": line[:80]})
                if not is_subsequence(cleaned, raw):
                    failures.append({"task": task, "kind": kind, "reason": "new_characters", "line": line[:80]})
                lengths.append(len(cleaned))
        rows.append({"task": task, "absence_lines": len(section_lines(report, rc.ABSENCE_HEADING, rc.CONFIRMATION_HEADING)),
                     "confirm_lines": len(section_lines(report, rc.CONFIRMATION_HEADING, None))})

    result = {
        "note": "存档 meta 不含 slot 明细，本检查对报告已印出的真实引句做清洗；集成行为由单测覆盖",
        "units": rows,
        "checks": {
            "absence_lines": absence_total,
            "confirmation_lines": confirm_total,
            "quotes_checked": len(lengths),
            "cleaned_length_max": max(lengths) if lengths else 0,
            "cleaned_length_median": statistics.median(lengths) if lengths else 0,
            "failures": len(failures),
            "pass": not failures,
        },
        "failure_rows": failures[:20],
    }
    (HERE / "rerender_check.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result["checks"], ensure_ascii=False, indent=1))
    raise SystemExit(0 if result["checks"]["pass"] else 1)


if __name__ == "__main__":
    main()
