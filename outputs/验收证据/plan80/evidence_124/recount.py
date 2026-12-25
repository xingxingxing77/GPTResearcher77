# -*- coding: utf-8 -*-
"""Erratum recount for evidence_123's stage-4 gate (2026-12-11).

The first gate counted every line after the "未覆盖/未完成方面" heading, which also
includes the "需要确认的信息" section; confirmation lines carry the words "尚未确认"
and were therefore counted as unknown declarations. This script re-reads evidence_123
read-only, splits the two sections, and reports both numbers separately.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
E123 = ROOT / "outputs" / "plan80" / "evidence_123"
WORK = E123 / "work" / "p80a"
DECL_HEADING = "## 未覆盖/未完成方面"
CONFIRM_HEADING = "## 需要确认的信息"
TASKS = [f"PE{i:02d}" for i in range(1, 13)]


def sections(report: str) -> tuple[list[str], list[str]]:
    decl_idx = report.find(DECL_HEADING)
    confirm_idx = report.find(CONFIRM_HEADING)
    gap: list[str] = []
    confirm: list[str] = []
    if decl_idx >= 0:
        end = confirm_idx if confirm_idx > decl_idx else len(report)
        gap = [
            line.strip()
            for line in report[decl_idx:end].splitlines()[1:]
            if line.strip().startswith("-")
        ]
    if confirm_idx >= 0:
        confirm = [
            line.strip()
            for line in report[confirm_idx:].splitlines()[1:]
            if line.strip().startswith("-")
        ]
    return gap, confirm


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    before = {
        f"P80A_PE{i:02d}_on": sha256(WORK / f"P80A_PE{i:02d}_on" / "report.md")
        for i in range(1, 13)
    }
    rows = []
    gap_unknown = gap_partial = gap_missing = confirmations = 0
    for task in TASKS:
        unit = f"{task}_on"
        report = (WORK / f"P80A_{unit}" / "report.md").read_text(encoding="utf-8")
        gap, confirm = sections(report)
        u = [line for line in gap if "未确认" in line]
        p = [line for line in gap if "部分回答" in line]
        m = [line for line in gap if "报告未回答" in line]
        gap_unknown += len(u)
        gap_partial += len(p)
        gap_missing += len(m)
        confirmations += len(confirm)
        rows.append(
            {
                "unit": f"P80A_{unit}",
                "gap_unknown_lines": len(u),
                "gap_partial_lines": len(p),
                "gap_missing_lines": len(m),
                "confirmation_entries": len(confirm),
            }
        )
    after = {
        f"P80A_PE{i:02d}_on": sha256(WORK / f"P80A_PE{i:02d}_on" / "report.md")
        for i in range(1, 13)
    }
    payload = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "reads": "outputs/plan80/evidence_123 (read-only)",
        "evidence_123_reports_unchanged": before == after,
        "gap_unknown_lines": gap_unknown,
        "gap_partial_lines": gap_partial,
        "gap_missing_lines": gap_missing,
        "confirmation_entries": confirmations,
        "first_gate_number": 5,
        "first_gate_error": "counted the confirmation section's '尚未确认' lines as unknown "
        "declarations because it scanned from the gap heading to the end of the report",
        "corrected_reading": {
            "unknown_gap_declarations": gap_unknown,
            "confirmation_entries": confirmations,
            "gate_limit": 5,
            "pass": gap_unknown <= 5,
        },
        "units": rows,
    }
    (OUT / "recount.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        json.dumps(
            {k: payload[k] for k in (
                "gap_unknown_lines",
                "gap_partial_lines",
                "gap_missing_lines",
                "confirmation_entries",
                "evidence_123_reports_unchanged",
                "corrected_reading",
            )},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
