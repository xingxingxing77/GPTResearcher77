# -*- coding: utf-8 -*-
"""计划 118 验收确定性检查：复用计划 99 的端到端检查，并新增 costs、timeline 与测试输出检查。"""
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


def _cost_checks(prefix: str, summary: dict[str, Any], checks: list[dict[str, Any]], add) -> None:
    costs = summary.get("costs") if isinstance(summary, dict) else None
    if not isinstance(costs, dict):
        add(f"{prefix}_result_has_costs", False, {"has_costs": summary.get("has_costs") if isinstance(summary, dict) else None})
        return
    total = float(costs.get("total_usd") or 0.0)
    by_step = costs.get("by_step") or {}
    values = [float(v or 0.0) for v in by_step.values()] if isinstance(by_step, dict) else []
    add(
        f"{prefix}_costs_positive_and_sum_matches",
        total > 0 and bool(values) and all(v > 0 for v in values) and abs(sum(values) - total) <= 1e-6,
        {"total_usd": total, "by_step": by_step, "sum": round(sum(values), 6)},
    )


def _timeline_checks(prefix: str, timelines: list[tuple[str, dict[str, Any]]], checks: list[dict[str, Any]], add) -> None:
    has_model = False
    has_steps = False
    purposes: set[str] = set()
    steps: set[str] = set()
    for _, data in timelines:
        for item in data.get("model") or []:
            if isinstance(item, dict):
                has_model = has_model or int(item.get("calls") or 0) > 0
                if item.get("step"):
                    purposes.add(str(item["step"]))
        for item in data.get("steps") or []:
            if isinstance(item, dict):
                has_steps = has_steps or int(item.get("calls") or 0) > 0
                if item.get("step"):
                    steps.add(str(item["step"]))
    add(
        f"{prefix}_timeline_present_and_records_model_steps",
        bool(timelines) and has_model and has_steps,
        {"files": [name for name, _ in timelines], "purposes": sorted(purposes), "steps": sorted(steps)},
    )


def main() -> int:
    checks: list[dict[str, Any]] = []

    def add(name: str, passed: bool, details: Any = None) -> None:
        checks.append({"check": name, "pass": bool(passed), "details": details})

    copy_manifest = read_json("copy_manifest.json", {})
    add(
        "copied_scripts_match_plan99_evidence",
        isinstance(copy_manifest, dict)
        and copy_manifest.get("source_unchanged") is True
        and all(v.get("equal") for v in (copy_manifest.get("copied") or {}).values()),
        copy_manifest,
    )

    health = read_json("health_plan99_backend.json", {})
    add(
        "backend_health_check",
        health.get("ollama") is True and health.get("dossier") is True and health.get("backend") is True,
        health,
    )
    lg_health = read_json("health_plan99_langgraph.json", {})
    add(
        "langgraph_health_check",
        lg_health.get("langgraph_port") == 2024 and bool(lg_health.get("assistant_id")),
        lg_health,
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
            and snap1.get("research_id") == "plan99-pe07-t1"
            and snap1.get("session_id") == "plan99-pe07-t1"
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
            and snap2.get("session_id") == "plan99-pe07-t1"
            and snap2.get("parent_research_id") == "plan99-pe07-t1"
            and reuse2.get("enabled") is True
            and str(reuse2.get("source_research_id") or "") == "plan99-pe07-t1"
            and int(reuse2.get("skipped_retrieval_count") or 0) >= 1,
            snap2,
        )
    else:
        add("backend_e2e_summary_present", False)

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
            and input1_task.get("research_id") == "plan99-pe07-lg-t1"
            and input1_task.get("session_id") == "plan99-pe07-lg-session",
            {"reuse_before": reuse_before_body, "input_task_keys": sorted(input1_task.keys())},
        )
        add(
            "langgraph_turn1_snapshot_submitted_and_readable",
            (submit1.get("body") or {}).get("saved") is True
            and bool(report1_body)
            and report1_body.get("session_id") == "plan99-pe07-lg-session"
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
            and input2_task.get("session_id") == "plan99-pe07-lg-session"
            and input2_task.get("parent_research_id") == "plan99-pe07-lg-t1"
            and (submit2.get("body") or {}).get("saved") is True
            and report2_body.get("session_id") == "plan99-pe07-lg-session"
            and report2_body.get("parent_research_id") == "plan99-pe07-lg-t1",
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
    else:
        add("langgraph_e2e_summary_present", False)

    direct = read_json("direct_e2e_summary.json")
    if isinstance(direct, dict):
        add(
            "direct_e2e_success",
            direct.get("ok") is True
            and int(direct.get("report_chars") or 0) > 0
            and direct.get("has_costs") is True
            and not direct.get("failure"),
            {k: direct.get(k) for k in ("ok", "report_chars", "has_costs", "failure", "wall_sec")},
        )
        _cost_checks("direct", direct, checks, add)
    else:
        add("direct_e2e_summary_present", False)

    back_timelines: list[tuple[str, dict[str, Any]]] = []
    for base_name in ("backend_outputs", "direct_outputs", "langgraph_outputs"):
        base = HERE / base_name
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("timeline.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            back_timelines.append((str(path.relative_to(HERE)), data))
    _timeline_checks("e2e", back_timelines, checks, add)

    # 真实模型端到端中无失败调用；失败调用记入时间线由假模型用例与测试输出验证。
    test_log = read_text("deterministic_tests_stdout.txt")
    add(
        "deterministic_tests_no_failure",
        bool(test_log.strip()) and "passed" in test_log and not re.search(r"\b\d+ failed\b", test_log),
        {"tail": test_log.strip().splitlines()[-3:] if test_log.strip() else []},
    )
    add(
        "failure_path_and_timeline_tests_present",
        "test_ma_failures.py" in test_log
        or "test_ma_failures" in test_log
        or (HERE / "deterministic_test_manifest.json").is_file(),
        {"manifest": read_json("deterministic_test_manifest.json", {})},
    )
    failure_check = read_json("failure_timeline_check.json", {})
    add(
        "failed_model_call_recorded_in_timeline",
        failure_check.get("passed") is True
        and (failure_check.get("timeline_model_entry") or {}).get("failures") == 1,
        failure_check,
    )
    memory_log = read_text("memory_tests_stdout.txt")
    add(
        "memory_tests_all_pass",
        "647 passed" in memory_log and not re.search(r"\b\d+ failed\b", memory_log),
        {"tail": memory_log.strip().splitlines()[-2:] if memory_log.strip() else []},
    )
    full_log = read_text("full_tests_stdout.txt")
    known_failures = [
        "test_write_md_to_pdf_filename.py::test_empty_filename_does_not_write_dot_pdf",
        "test_mcp.py::test_web_search_mcp",
        "test_mcp.py::test_github_mcp",
        "test_serper_returns_list.py::test_search_returns_list_when_response_none",
        "test_serper_returns_list.py::test_search_returns_list_when_body_unparseable",
        "test_serper_returns_list.py::test_search_returns_list_when_json_null",
    ]
    failed_lines = [ln for ln in full_log.splitlines() if ln.startswith("FAILED ")]
    full_ok = (
        "1332 passed" in full_log
        and len(failed_lines) == 6
        and all(any(name in ln for ln in failed_lines) for name in known_failures)
    )
    add(
        "full_tests_no_new_failures",
        full_ok,
        {"failed": failed_lines, "tail": full_log.strip().splitlines()[-1:] if full_log.strip() else []},
    )
    role_logs = sorted(HERE.glob("task_*_*.json"))
    role_logs = [p for p in role_logs if not p.name.endswith("_timeline.json")]
    add(
        "role_progress_event_logs_copied",
        len(role_logs) >= 2,
        {"files": [p.name for p in role_logs]},
    )

    passed = sum(1 for item in checks if item["pass"])
    result = {
        "plan": "118",
        "date": "2026-12-22",
        "frozen_commit": read_json("run_meta.json", {}).get("frozen_commit"),
        "total": len(checks),
        "passed": passed,
        "failed": len(checks) - passed,
        "all_pass": passed == len(checks),
        "checks": checks,
    }
    (HERE / "verify_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"total": result["total"], "passed": passed, "failed": result["failed"], "all_pass": result["all_pass"]}, ensure_ascii=False))
    for item in checks:
        if not item["pass"]:
            print(json.dumps({"FAIL": item["check"], "details": item["details"]}, ensure_ascii=False)[:1200])
    return 0 if result["all_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
