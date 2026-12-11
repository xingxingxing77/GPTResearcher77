# -*- coding: utf-8 -*-
"""Diagnose each stage-4 subquestion: mapping, product status, declaration, confirmation.

No model calls. Reads work/p80a, pipeline_eval/p80a, mapping/p80a.json.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

OUT = Path(__file__).resolve().parent
WORK = OUT / "work"
OUT_ROOT = "p80a"
FROZEN = OUT.parents[2] / "outputs" / "wm_eval_partial_v5" / "frozen"
DECL_HEADING = "## 未覆盖/未完成方面"
CONFIRM_HEADING = "## 需要确认的信息"


def split_sections(report: str) -> tuple[str, list[str], list[str]]:
    decl_idx = report.find(DECL_HEADING)
    confirm_idx = report.find(CONFIRM_HEADING)
    cut = min([i for i in (decl_idx, confirm_idx) if i >= 0], default=-1)
    body = report[:cut] if cut >= 0 else report
    decl = []
    confirm = []
    if decl_idx >= 0:
        end = confirm_idx if confirm_idx > decl_idx else len(report)
        decl = [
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
    return body, decl, confirm


def main() -> int:
    tasks = json.loads((FROZEN / "tasks.json").read_text(encoding="utf-8"))["tasks"]
    mapping = json.loads((OUT / "mapping" / "p80a.json").read_text(encoding="utf-8"))["consensus"]
    evals = json.loads(
        (OUT / "pipeline_eval" / "p80a" / "evaluator_results.json").read_text(encoding="utf-8")
    )["consensus"]
    rows = []
    for task in tasks:
        tid = task["task_id"]
        unit = f"P80A_{tid}_on"
        report = (WORK / OUT_ROOT / unit / "report.md").read_text(encoding="utf-8")
        meta = json.loads((WORK / OUT_ROOT / unit / "meta.json").read_text(encoding="utf-8"))
        facets = (meta.get("task_state") or {}).get("facets") or []
        body, decl_lines, confirm_lines = split_sections(report)
        for sub in task["sub_questions"]:
            key = f"{tid}|{sub['subq_id']}"
            mapped = [i for i in (mapping.get(key) or []) if isinstance(i, int) and 0 <= i < len(facets)]
            matched = [facets[i] for i in mapped]
            truth = evals.get(key)
            # a declaration line counts if it names the same facet text prefix
            decl_hit = [
                line
                for line in decl_lines
                if any(str(f.get("text") or "")[:12] in line for f in matched)
                or any(str(line.split("：")[0])[:12] in str(f.get("text") or "") for f in matched)
            ]
            confirm_hit = [
                line
                for line in confirm_lines
                if any(str(f.get("text") or "")[:12] in line for f in matched)
                or any(str(line.split("：")[0])[:12] in str(f.get("text") or "") for f in matched)
            ]
            rows.append(
                {
                    "subq": sub["subq_id"],
                    "text": sub["text"],
                    "expected_answerable": sub["expected_answerable"],
                    "truth": truth,
                    "mapped_facets": len(mapped),
                    "facet_status": [f.get("answer_status") for f in matched],
                    "facet_verified_by": [f.get("answer_verified_by") for f in matched],
                    "decl_lines": len(decl_hit),
                    "confirm_lines": len(confirm_hit),
                    "body_chars": len(body),
                }
            )
    (OUT / "diagnose_123.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    for row in rows:
        flag = ""
        if row["truth"] is False and not row["decl_lines"] and not row["confirm_lines"]:
            flag = "SILENT"
        print(
            f"{row['subq']:<10} truth={str(row['truth']):<5} mapped={row['mapped_facets']} "
            f"status={','.join(str(x) for x in row['facet_status']) or '-':<20} "
            f"decl={row['decl_lines']} conf={row['confirm_lines']} {flag}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
