# -*- coding: utf-8 -*-
"""Stage-4 product-side gate for evidence_123 (no model calls).

Checks the plan 80 fourth-stage gates that do not need blind ratings:
  - unit errors or empty reports <= 2
  - unknown declarations <= 5
  - every unit's runtime guard saw deepseek-v4.1-flash and 'low'
Silent misses are measured later by the blind ratings + compute step.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

OUT = Path(__file__).resolve().parent
WORK = OUT / "work"
OUT_ROOT = "p80a"
DECL_HEADING = "## 未覆盖/未完成方面"
CONFIRM_HEADING = "## 需要确认的信息"
PREFIX = "P80A"
TASKS = [f"PE{i:02d}" for i in range(1, 13)]


def decl_lines(report: str) -> list[str]:
    index = report.find(DECL_HEADING)
    if index < 0:
        return []
    section = report[index:].splitlines()[1:]
    return [line.strip() for line in section if line.strip().startswith("-")]


def main() -> int:
    units = []
    unknown = partial = missing = 0
    errors = 0
    empty = 0
    cost = 0.0
    guard_ok = True
    guard_text = []
    for task in TASKS:
        unit = f"{PREFIX}_{task}_on"
        unit_dir = WORK / OUT_ROOT / unit
        meta_path = unit_dir / "meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
        report_path = unit_dir / "report.md"
        report = report_path.read_text(encoding="utf-8") if report_path.is_file() else ""
        lines = decl_lines(report)
        u = sum(1 for line in lines if "未确认" in line)
        p = sum(1 for line in lines if "部分回答" in line)
        m = sum(1 for line in lines if "报告未回答" in line)
        unknown += u
        partial += p
        missing += m
        err = str(meta.get("error") or "")
        if err:
            errors += 1
        if not report.strip():
            empty += 1
        cost += float(meta.get("cost_usd") or 0)
        guard_path = WORK / f"runner_guard_{unit}.json"
        guard = json.loads(guard_path.read_text(encoding="utf-8")) if guard_path.is_file() else {}
        ok = bool(guard.get("all_requests_low")) and bool(guard.get("all_models_match"))
        guard_ok = guard_ok and ok
        if not ok:
            guard_text.append(unit)
        units.append(
            {
                "unit": unit,
                "error": err,
                "report_chars": len(report),
                "unknown_lines": u,
                "partial_lines": p,
                "missing_lines": m,
                "cost_usd": meta.get("cost_usd"),
                "guard_ok": ok,
                "answer_coverage_seconds": (meta.get("task_state") or {}).get(
                    "answer_coverage_seconds"
                ),
                "wall_sec": meta.get("wall_sec"),
            }
        )
    gates = {
        "units_12": len(units) == 12 and all(row["report_chars"] > 0 or row["error"] for row in units),
        "error_or_empty_le_2": errors + empty <= 2,
        "unknown_le_5": unknown <= 5,
        "guards_ok": guard_ok,
    }
    payload = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "unknown_lines": unknown,
        "partial_lines": partial,
        "whole_missing_lines": missing,
        "errors": errors,
        "empty_reports": empty,
        "cost_usd": round(cost, 6),
        "guard_failures": guard_text,
        "gates": gates,
        "pass": all(gates.values()),
        "units": units,
    }
    (OUT / "stage4_gate.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(json.dumps({k: payload[k] for k in ("unknown_lines", "errors", "empty_reports", "cost_usd", "gates", "pass")}, ensure_ascii=False, indent=2))
    return 0 if payload["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
