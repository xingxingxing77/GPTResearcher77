# -*- coding: utf-8 -*-
"""plan/99 确定性检查：阶段一测试/类型/编译/审计；阶段二输出存在时一并核对。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent


def read_json(name: str, default: Any = None) -> Any:
    path = HERE / name
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def read_text(name: str) -> str:
    path = HERE / name
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def exit_zero(text: str) -> bool:
    return bool(re.search(r"exit=0\s*$", text.strip()))


def main() -> int:
    checks: list[dict[str, Any]] = []

    def add(name: str, passed: bool, details: Any = None) -> None:
        checks.append({"check": name, "pass": bool(passed), "details": details})

    gate1 = read_text("gate1_stdout.txt")
    unit = read_text("frontend_unit_stdout.txt")
    tsc = read_text("tsc_stdout.txt")
    compileall = read_text("compileall_stdout.txt")
    audit_text = read_text("audit_stdout.txt")
    audit = read_json("audit_product_diff.json", {})
    related = read_text("backend_related_tests_stdout.txt")

    gate1_match = re.search(r"(\d+) passed", gate1)
    add(
        "gate1_memory_tests_pass",
        exit_zero(gate1)
        and bool(gate1_match)
        and int(gate1_match.group(1)) >= 590
        and not re.search(r"\b\d+ failed\b", gate1),
        {"passed": int(gate1_match.group(1)) if gate1_match else None},
    )
    add(
        "related_backend_tests_pass",
        exit_zero(related) and "passed" in related and "failed" not in related,
        {"tail": related.strip().splitlines()[-2:]},
    )
    unit_match = re.search(r"# pass (\d+)", unit)
    add(
        "frontend_unit_tests_pass",
        exit_zero(unit)
        and "# fail 0" in unit
        and bool(unit_match)
        and int(unit_match.group(1)) >= 24,
        {"pass": int(unit_match.group(1)) if unit_match else None},
    )
    add(
        "tsc_noemit_passes",
        exit_zero(tsc) and "error TS" not in tsc,
        {"tail": tsc.strip().splitlines()[-3:]},
    )
    add("compileall_passes", exit_zero(compileall), {"tail": compileall.strip().splitlines()[-3:]})
    audit_hits = (
        audit.get("product", {}).get("hit_counts", {})
        if isinstance(audit, dict)
        else {}
    )
    audit_test_hits = (
        audit.get("tests", {}).get("hit_counts", {}) if isinstance(audit, dict) else {}
    )
    audit_front_hits = (
        audit.get("frontend", {}).get("hit_counts", {}) if isinstance(audit, dict) else {}
    )
    add(
        "shape_audit_zero_hits",
        exit_zero(audit_text)
        and sum(audit_hits.values()) == 0
        and sum(audit_test_hits.values()) == 0
        and sum(audit_front_hits.values()) == 0,
        {
            "product": audit_hits,
            "tests": audit_test_hits,
            "frontend": audit_front_hits,
        },
    )

    backend_summary = read_json("backend_e2e_summary.json")
    if isinstance(backend_summary, dict):
        turn1 = backend_summary.get("turn1") or {}
        snap1 = turn1.get("snapshot") or {}
        turn2 = backend_summary.get("turn2") or {}
        snap2 = turn2.get("snapshot") or {}
        followup = backend_summary.get("followup") or {}
        control = backend_summary.get("control") or {}
        followup_doc = read_json("backend_followup.json", {})
        followup_text = str(
            (((followup_doc.get("response") or {}).get("response") or {}).get("content") or "")
        )
        add(
            "backend_turn1_snapshot_valid",
            bool(snap1)
            and snap1.get("research_id") == backend_summary.get("research_id_expected", "plan99-pe02-t1")
            and snap1.get("session_id") == "plan99-pe02-t1"
            and not snap1.get("parent_research_id")
            and snap1.get("evidence", 0) >= 1
            and snap1.get("citations_continuous") is True
            and snap1.get("evidence", 0) <= 40
            and snap1.get("reuse_evidence", 0) <= 20
            and snap1.get("reuse_max_text", 0) <= 1200
            and snap1.get("bytes", 0) <= 65536,
            snap1,
        )
        add(
            "backend_followup_uses_snapshot_and_cites",
            followup.get("status_code") == 200
            and (followup.get("metadata") or {}).get("task_memory_used") is True
            and bool(followup_text.strip())
            and bool(re.search(r"\[c?\d+", followup_text)),
            {"metadata": followup.get("metadata"), "chars": len(followup_text)},
        )
        add(
            "backend_control_without_id_has_no_task_memory",
            control.get("status_code") == 200
            and (control.get("metadata") or {}).get("task_memory_used") is False,
            control,
        )
        reuse2 = snap2.get("reuse") or {}
        add(
            "backend_turn2_reuses_previous_evidence",
            bool(snap2)
            and snap2.get("session_id") == "plan99-pe02-t1"
            and snap2.get("parent_research_id") == "plan99-pe02-t1"
            and reuse2.get("enabled") is True
            and str(reuse2.get("source_research_id") or "") == "plan99-pe02-t1"
            and int(reuse2.get("skipped_retrieval_count") or 0) >= 1,
            snap2,
        )

    langgraph_summary = read_json("langgraph_e2e_summary.json")
    if isinstance(langgraph_summary, dict):
        reuse_before = read_json("langgraph_reuse_before_turn1.json", {})
        input1 = read_json("langgraph_turn1_input.json", {})
        submit1 = read_json("langgraph_turn1_snapshot_submit.json", {})
        report1 = read_json("langgraph_turn1_report_get.json", {})
        followup = read_json("langgraph_turn1_followup.json", {})
        reuse2 = read_json("langgraph_reuse_turn2.json", {})
        input2 = read_json("langgraph_turn2_input.json", {})
        submit2 = read_json("langgraph_turn2_snapshot_submit.json", {})
        report2 = read_json("langgraph_turn2_report_get.json", {})
        cross = read_json("langgraph_cross_session_reuse.json", {})
        reuse_before_body = reuse_before.get("body") or {}
        reuse2_body = reuse2.get("body") or {}
        cross_body = cross.get("body") or {}
        input1_task = input1.get("task") or {}
        input2_task = input2.get("task") or {}
        report1_body = (report1.get("body") or {}).get("report") or {}
        report2_body = (report2.get("body") or {}).get("report") or {}
        followup_response = followup.get("body") or {}
        followup_metadata = (followup_response.get("response") or {}).get("metadata") or {}
        add(
            "langgraph_turn1_reuse_empty_and_input_has_session",
            reuse_before.get("status_code") == 200
            and reuse_before_body.get("reuse") is None
            and input1_task.get("research_id") == "plan99-pe02-lg-t1"
            and input1_task.get("session_id") == "plan99-pe02-lg-session",
            {"reuse_before": reuse_before_body, "input_task_keys": sorted(input1_task.keys())},
        )
        add(
            "langgraph_turn1_snapshot_submitted_and_readable",
            (submit1.get("body") or {}).get("saved") is True
            and bool(report1_body)
            and report1_body.get("session_id") == "plan99-pe02-lg-session"
            and followup_metadata.get("task_memory_used") is True,
            {
                "submit": submit1.get("body"),
                "report_session_id": report1_body.get("session_id"),
                "followup_metadata": followup_metadata,
            },
        )
        reuse_payload2 = reuse2_body.get("reuse")
        add(
            "langgraph_turn2_reuse_and_session_fields",
            reuse2.get("status_code") == 200
            and isinstance(reuse_payload2, dict)
            and reuse_payload2.get("enabled") is True
            and input2_task.get("session_reuse") == reuse_payload2
            and input2_task.get("session_id") == "plan99-pe02-lg-session"
            and input2_task.get("parent_research_id") == "plan99-pe02-lg-t1"
            and (submit2.get("body") or {}).get("saved") is True
            and report2_body.get("session_id") == "plan99-pe02-lg-session"
            and report2_body.get("parent_research_id") == "plan99-pe02-lg-t1",
            {
                "reuse_enabled": (reuse_payload2 or {}).get("enabled")
                if isinstance(reuse_payload2, dict)
                else None,
                "report_session_id": report2_body.get("session_id"),
                "report_parent_research_id": report2_body.get("parent_research_id"),
            },
        )
        add(
            "langgraph_cross_session_reuse_empty",
            cross.get("status_code") == 200 and cross_body.get("reuse") is None,
            cross_body,
        )

    ordinary_summary = read_json("ordinary_smoke_summary.json")
    if isinstance(ordinary_summary, dict):
        ordinary_snapshot = ordinary_summary.get("snapshot") or {}
        add(
            "ordinary_path_no_regression",
            ordinary_summary.get("errors") == 0
            and int(ordinary_summary.get("report_chars") or 0) > 0
            and ordinary_summary.get("snapshot_present") is True
            and ordinary_snapshot.get("research_id") == "plan99-pe02-ordinary"
            and ordinary_snapshot.get("session_id") == "plan99-pe02-ordinary"
            and not ordinary_snapshot.get("parent_research_id")
            and int(ordinary_snapshot.get("evidence") or 0) >= 1,
            ordinary_summary,
        )

    passed = sum(1 for item in checks if item["pass"])
    result = {
        "total": len(checks),
        "passed": passed,
        "failed": len(checks) - passed,
        "stage2_checked": isinstance(backend_summary, dict) or isinstance(langgraph_summary, dict),
        "checks": checks,
    }
    (HERE / "verify_result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({"total": result["total"], "passed": passed, "failed": result["failed"]}, ensure_ascii=False))
    for item in checks:
        if not item["pass"]:
            print(f"FAIL: {item['check']}")
    return 0 if result["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
