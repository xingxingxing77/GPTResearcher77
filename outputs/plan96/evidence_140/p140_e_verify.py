# -*- coding: utf-8 -*-
"""plan/96：浏览器端到端与单测结果的确定性检查（不调用模型）。"""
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
    except Exception:
        return default


def read_text(name: str) -> str:
    path = HERE / name
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def main() -> int:
    expectations = read_json("expectations.json", {})
    api = read_json("reports_api_result.json", {})
    e2e = read_json("browser_e2e_result.json", {})
    events = read_json("network_events.json", [])
    payloads = read_json("ws_start_payloads.json", [])
    detail_state = read_json("detail_page_state.json", {})
    chat = read_json("ordinary_chat.json", {})
    snapshot1 = read_json("turn1_snapshot.json", {})
    snapshot2 = read_json("turn2_snapshot.json", {})
    snapshot3 = read_json("turn3_snapshot.json", {})

    tsc = read_text("tsc_stdout.txt")
    unit = read_text("frontend_unit_stdout.txt")
    compileall = read_text("compileall_stdout.txt")
    gate1 = read_text("gate1_stdout.txt")

    checks: list[dict[str, Any]] = []

    def add(check: str, passed: bool, details: Any = None) -> None:
        checks.append({"check": check, "pass": bool(passed), "details": details})

    # 1. 编译与单测
    gate1_match = re.search(r"(\d+) passed", gate1)
    add(
        "tsc_noemit_passes",
        "exit=0" in tsc and "error TS" not in tsc,
        {"tail": tsc.strip().splitlines()[-3:] if tsc.strip() else []},
    )
    add(
        "frontend_unit_tests_pass",
        "exit=0" in unit and "# fail 0" in unit and "pass 19" in unit,
        {"tail": unit.strip().splitlines()[-8:]},
    )
    add("backend_compileall_passes", "exit=0" in compileall, {"output": compileall.strip()})
    add(
        "gate1_memory_tests_pass",
        "exit=0" in gate1 and bool(gate1_match) and not re.search(r"\b\d+ failed\b", gate1),
        {"passed": int(gate1_match.group(1)) if gate1_match else None},
    )

    # 2. 报告字段存取
    add(
        "reports_api_field_checks_pass",
        bool(api.get("all_pass")) and api.get("total", 0) >= 6 and api.get("passed") == api.get("total"),
        {"total": api.get("total"), "passed": api.get("passed"), "failed": api.get("failed")},
    )
    add(
        "legacy_report_and_continue_context_covered_by_unit",
        "resolveReportSessionId uses stored session_id and falls back to report id" in unit
        and "buildContinueRequest falls back to report id for legacy reports" in unit
        and "resolveRunSessionContext keeps new research in its own session" in unit
        and "stageContinueRequest and consumePendingContinueRequest round-trip once" in unit,
        "前端单测 researchSession.test.ts 4 组用例均通过",
    )

    turns = e2e.get("turns") or {}
    turn1 = turns.get("turn1") or {}
    turn2 = turns.get("turn2") or {}
    turn3 = turns.get("turn3") or {}

    r1 = str(((turn1.get("report") or {}).get("id")) or "")
    r2 = str(((turn2.get("report") or {}).get("id")) or "")
    r3 = str(((turn3.get("report") or {}).get("id")) or "")

    def start_event(research_id: str) -> dict[str, Any]:
        for event in events:
            if event.get("kind") != "ws_send":
                continue
            data = str(event.get("data") or "")
            if not data.startswith("start "):
                continue
            try:
                payload = json.loads(data[len("start ") :])
            except Exception:
                continue
            if str(payload.get("research_id") or "") == research_id:
                return {"payload": payload, "page": event.get("page"), "at": event.get("at")}
        return {}

    ev1 = start_event(r1)
    ev2 = start_event(r2)
    ev3 = start_event(r3)

    p1 = ev1.get("payload") or {}
    p2 = ev2.get("payload") or {}
    p3 = ev3.get("payload") or {}
    rf1 = turn1.get("report") or {}
    rf2 = turn2.get("report") or {}
    rf3 = turn3.get("report") or {}
    b1 = turn1.get("report_fields") or {}
    b2 = turn2.get("report_fields") or {}
    b3 = turn3.get("report_fields") or {}

    session1 = str(rf1.get("session_id") or b1.get("session_id") or "")
    session2 = str(rf2.get("session_id") or b2.get("session_id") or "")
    session3 = str(rf3.get("session_id") or b3.get("session_id") or "")

    # 3. 页面同会话入口（首页报告区 + 详情页）
    add(
        "turn1_ordinary_start_payload",
        bool(r1)
        and p1.get("research_id") == r1
        and p1.get("session_id") == r1
        and not p1.get("parent_research_id")
        and ev1.get("page") == "/",
        {
            "research_id": p1.get("research_id"),
            "session_id": p1.get("session_id"),
            "parent_research_id": p1.get("parent_research_id"),
            "page": ev1.get("page"),
        },
    )
    add(
        "home_report_continue_entry_triggers_turn2",
        bool(r1 and r2 and r2 != r1)
        and p2.get("research_id") == r2
        and p2.get("session_id") == session1
        and p2.get("parent_research_id") == r1
        and ev2.get("page") == "/",
        {
            "turn1_id": r1,
            "turn1_session_id": session1,
            "turn2_id": r2,
            "turn2_payload": {
                "research_id": p2.get("research_id"),
                "session_id": p2.get("session_id"),
                "parent_research_id": p2.get("parent_research_id"),
            },
            "turn2_start_page": ev2.get("page"),
        },
    )
    detail_fetch_r2 = any(
        event.get("kind") == "fetch"
        and str(event.get("url") or "").endswith(f"/api/reports/{r2}")
        and str(event.get("page") or "").startswith(f"/research/{r2}")
        for event in events
    )
    detail_has_button = "同会话继续研究" in (detail_state.get("buttons") or [])
    add(
        "detail_page_reopen_entry_triggers_turn3",
        bool(r2 and r3 and r3 not in {r1, r2})
        and detail_fetch_r2
        and detail_has_button
        and str(turn3.get("triggered_from") or "") == f"/research/{r2}"
        and p3.get("research_id") == r3
        and p3.get("session_id") == session2
        and p3.get("parent_research_id") == r2
        and ev3.get("page") == "/",
        {
            "turn2_id": r2,
            "turn2_session_id": session2,
            "detail_fetch_r2_on_detail_page": detail_fetch_r2,
            "detail_continue_button_present": detail_has_button,
            "triggered_from": turn3.get("triggered_from"),
            "turn3_id": r3,
            "turn3_payload": {
                "research_id": p3.get("research_id"),
                "session_id": p3.get("session_id"),
                "parent_research_id": p3.get("parent_research_id"),
            },
            "turn3_start_page": ev3.get("page"),
        },
    )

    # 4. 新报告保存与复用
    reuse2 = snapshot2.get("reuse") or {}
    reused2 = reuse2.get("reused") or []
    add(
        "turn2_report_saved_with_session_fields",
        bool(r2)
        and rf2.get("session_id") == session1
        and rf2.get("parent_research_id") == r1
        and b2.get("session_id") == session1
        and b2.get("parent_research_id") == r1
        and int(b2.get("answer_chars") or 0) > 0
        and snapshot2.get("session_id") == session1
        and snapshot2.get("parent_research_id") == r1,
        {
            "report_fields": b2,
            "history_fields": {
                "session_id": rf2.get("session_id"),
                "parent_research_id": rf2.get("parent_research_id"),
            },
            "snapshot_session_id": snapshot2.get("session_id"),
            "snapshot_parent_research_id": snapshot2.get("parent_research_id"),
        },
    )
    add(
        "turn2_snapshot_reuses_previous_evidence",
        bool(reuse2.get("enabled"))
        and reuse2.get("source_research_id") == r1
        and bool(reused2)
        and int(reuse2.get("skipped_retrieval_count") or 0) >= 1,
        {
            "enabled": reuse2.get("enabled"),
            "source_research_id": reuse2.get("source_research_id"),
            "reused_count": len(reused2),
            "skipped_retrieval_count": reuse2.get("skipped_retrieval_count"),
            "unmatched_subqueries": reuse2.get("unmatched_subqueries"),
        },
    )

    # 5. 刷新/重开可继续
    add(
        "turn3_report_saved_with_updated_parent_same_session",
        bool(r3)
        and rf3.get("session_id") == session2 == session1
        and rf3.get("parent_research_id") == r2
        and b3.get("session_id") == session1
        and b3.get("parent_research_id") == r2
        and snapshot3.get("session_id") == session1
        and snapshot3.get("parent_research_id") == r2,
        {
            "report_fields": b3,
            "session_ids": {"turn1": session1, "turn2": session2, "turn3": session3},
            "parent_research_id": rf3.get("parent_research_id"),
            "snapshot_parent_research_id": snapshot3.get("parent_research_id"),
        },
    )

    # 6. 普通新建不回归
    reuse1 = snapshot1.get("reuse")
    add(
        "turn1_no_parent_and_no_previous_reuse",
        bool(r1)
        and rf1.get("session_id") == r1
        and not rf1.get("parent_research_id")
        and b1.get("session_id") == r1
        and not b1.get("parent_research_id")
        and not snapshot1.get("parent_research_id")
        and (reuse1 is None or not (reuse1 or {}).get("enabled")),
        {
            "report_fields": b1,
            "snapshot_reuse": reuse1,
            "snapshot_parent_research_id": snapshot1.get("parent_research_id"),
        },
    )
    chat_response = (chat.get("response") or {}).get("response") or {}
    chat_content = str(chat_response.get("content") or "")
    add(
        "ordinary_chat_api_works",
        chat.get("status_code") == 200 and bool(chat_content.strip()),
        {
            "status_code": chat.get("status_code"),
            "latency_sec": chat.get("latency_sec"),
            "response_chars": len(chat_content),
            "response_preview": chat_content[:200],
        },
    )

    # 7. 证据文件齐全
    required_files = [
        "expectations.json",
        "p140_a_reports_api.py",
        "p140_b_dossier_server.py",
        "p140_c_e2e_browser.py",
        "browser_init.js",
        "reports_api_result.json",
        "browser_e2e_result.json",
        "network_events.json",
        "ws_start_payloads.json",
        "events_after_turn1.json",
        "events_after_turn2.json",
        "ordinary_chat.json",
        "turn1_snapshot.json",
        "turn2_snapshot.json",
        "turn3_snapshot.json",
        "detail_page_state.json",
        "01_home_report_turn1.png",
        "02_home_report_turn2.png",
        "03_detail_report_turn2.png",
        "04_home_report_turn3.png",
        "turn1_report.md",
        "turn2_report.md",
        "turn3_report.md",
        "tsc_stdout.txt",
        "frontend_unit_stdout.txt",
        "compileall_stdout.txt",
        "gate1_stdout.txt",
    ]
    missing = [name for name in required_files if not (HERE / name).is_file()]
    add(
        "evidence_files_present",
        not missing,
        {"missing": missing, "required_count": len(required_files)},
    )

    result = {
        "total": len(checks),
        "passed": sum(1 for item in checks if item["pass"]),
        "failed": [item["check"] for item in checks if not item["pass"]],
        "all_pass": all(item["pass"] for item in checks),
        "checks": checks,
    }
    (HERE / "verify_result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if result["all_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
