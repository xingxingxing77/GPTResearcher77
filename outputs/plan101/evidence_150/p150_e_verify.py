# -*- coding: utf-8 -*-
"""plan/101 证据确定性检查：按预注册判据汇总 evidence_150。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent

checks: list[dict[str, Any]] = []


def read_text(name: str) -> str:
    path = HERE / name
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def read_json(name: str) -> Any:
    path = HERE / name
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def add(name: str, passed: bool, category: str, details: Any = None) -> None:
    checks.append(
        {"check": name, "category": category, "pass": bool(passed), "details": details}
    )


def exit_zero(text: str) -> bool:
    return bool(re.search(r"exit=0\b", text)) or 'exit="0"' in text


def log_metrics(text: str, chat_pattern: str) -> dict[str, Any]:
    starts = [m.start() for m in re.finditer(r"收到 WebSocket 消息：start", text)]
    segments: list[str] = []
    if starts:
        for index, start in enumerate(starts):
            end = starts[index + 1] if index + 1 < len(starts) else len(text)
            segments.append(text[start:end])
    else:
        segments = [text]
    def count(pattern: str, seg: str) -> int:
        return len(re.findall(pattern, seg))
    per_seg = [
        {
            "model_calls": count(chat_pattern, seg),
            "fact_check_rounds": count(r"正在核查汇总草稿中的事实", seg),
            "fact_check_failed_rounds": count(r"事实核查发现问题", seg),
            "fact_check_pass_count": count(r"草稿已通过事实核查", seg),
            "fallback_count": count(r"结构化解析失败", seg),
            "empty_llm_responses": count(r"LLM 返回空响应", seg),
        }
        for seg in segments
    ]
    totals = {
        key: sum(seg[key] for seg in per_seg)
        for key in (
            "model_calls",
            "fact_check_rounds",
            "fact_check_failed_rounds",
            "fact_check_pass_count",
            "fallback_count",
            "empty_llm_responses",
        )
    }
    return {"segments": per_seg, "totals": totals}


def main() -> int:
    # 1. 阶段一检查
    gate1 = read_text("gate1_stdout.txt")
    m = re.search(r"(\d+) passed", gate1)
    add(
        "gate1_memory_tests_pass",
        exit_zero(gate1) and bool(m) and int(m.group(1)) >= 614 and "failed" not in gate1,
        "防改坏",
        {"passed": int(m.group(1)) if m else None},
    )
    related = read_text("backend_related_tests_stdout.txt")
    m2 = re.search(r"(\d+) passed", related)
    add(
        "related_multiagent_tests_pass",
        exit_zero(related) and bool(m2) and int(m2.group(1)) >= 22,
        "防改坏",
        {"passed": int(m2.group(1)) if m2 else None},
    )
    front = read_text("frontend_unit_stdout.txt")
    m3 = re.search(r"# pass (\d+)", front)
    add(
        "frontend_unit_tests_pass",
        exit_zero(front) and bool(m3) and int(m3.group(1)) >= 24 and "# fail 0" in front,
        "防改坏",
        {"pass": int(m3.group(1)) if m3 else None},
    )
    tsc = read_text("tsc_stdout.txt")
    add("tsc_noemit_passes", exit_zero(tsc) and "error TS" not in tsc, "防改坏", {"tail": tsc[-300:]})
    compileall_text = read_text("compileall_stdout.txt")
    add("compileall_passes", exit_zero(compileall_text), "防改坏", {"tail": compileall_text[-300:]})
    audit_text = read_text("audit_stdout.txt")
    audit = read_json("audit_product_diff.json") or {}
    hit_sum = 0
    for part in ("product", "tests", "frontend"):
        hit_sum += sum((audit.get(part) or {}).get("hit_counts", {}).values())
    add(
        "shape_audit_zero_hits",
        exit_zero(audit_text) and audit.get("product") is not None and hit_sum == 0,
        "防改坏",
        {"hit_sum": hit_sum, "range": audit.get("range")},
    )

    # 2. 注错夹具
    probe = read_json("injected_error_probe.json") or {}
    probe_checks = probe.get("checks") or {}
    add(
        "injected_error_probe_passes",
        bool(probe) and bool(probe_checks) and all(bool(v) for v in probe_checks.values()),
        "修法目标",
        {"checks": probe_checks, "round1_issues": len((probe.get("round1") or {}).get("issues") or []), "round2_issues": len((probe.get("round2") or {}).get("issues") or [])},
    )

    # 3. 真实后端多智能体 PE02/PE07
    baseline = read_json("baseline_metrics.json") or {}
    task_metrics: dict[str, Any] = {}
    for task in ("PE02", "PE07"):
        summary = read_json(f"{task}/backend_e2e_summary.json") or {}
        log = read_text(f"{task}/work/backend.log")
        metrics = log_metrics(log, r"HTTP Request: POST https://opencode\.ai/zen/go/v1/chat/completions")
        base = baseline.get(task) or {}
        turn1 = summary.get("turn1") or {}
        snap1 = turn1.get("snapshot") or {}
        turn2 = summary.get("turn2") or {}
        snap2 = turn2.get("snapshot") or {}
        reuse = snap2.get("reuse") or {}
        followup = summary.get("followup") or {}
        control = summary.get("control") or {}
        followup_doc = read_json(f"{task}/backend_followup.json") or {}
        followup_text = str(
            (((followup_doc.get("response") or {}).get("response") or {}).get("content") or "")
        )
        clean_errors = (
            int(turn1.get("errors") or 0) == 0
            and int(turn2.get("errors") or 0) == 0
            and not (HERE / task / "backend_e2e_error.txt").exists()
            and metrics["totals"]["fallback_count"] == 0
            and metrics["totals"]["empty_llm_responses"] == 0
        )
        add(
            f"{task}_backend_turn1_report_snapshot",
            bool(summary)
            and int(turn1.get("errors") or 0) == 0
            and int(turn1.get("report_chars") or 0) > 0
            and bool(snap1)
            and int(snap1.get("evidence") or 0) >= 1
            and snap1.get("citations_continuous") is True
            and snap1.get("truncated") is False,
            "修法目标",
            {"turn1": turn1},
        )
        add(
            f"{task}_backend_followup_and_control",
            int(followup.get("status_code") or 0) == 200
            and (followup.get("metadata") or {}).get("task_memory_used") is True
            and bool(re.search(r"\[c?\d+", followup_text))
            and (control.get("metadata") or {}).get("task_memory_used") is False,
            "防改坏",
            {"followup_meta": followup.get("metadata"), "followup_chars": len(followup_text), "control_meta": control.get("metadata")},
        )
        t1_id = str(snap1.get("research_id") or "")
        add(
            f"{task}_backend_turn2_reuse",
            int(turn2.get("errors") or 0) == 0
            and int(turn2.get("report_chars") or 0) > 0
            and reuse.get("enabled") is True
            and str(reuse.get("source_research_id") or "") == t1_id
            and int(reuse.get("skipped_retrieval_count") or 0) >= 1,
            "修法目标",
            {"turn2": turn2, "reuse_enabled": reuse.get("enabled"), "skipped": reuse.get("skipped_retrieval_count")},
        )
        rev_count = int(summary.get("fact_check_revision_count_from_log") or 0)
        add(
            f"{task}_fact_check_real_and_bounded",
            clean_errors
            and metrics["totals"]["fact_check_pass_count"] >= 1
            and rev_count <= 2,
            "修法目标",
            {"revision_count": rev_count, "metrics": metrics, "errors": [turn1.get("errors"), turn2.get("errors")]},
        )
        turn1_metrics = metrics["segments"][0] if metrics["segments"] else {}
        base_full_calls = int(base.get("baseline_full_two_turn_model_calls") or 0)
        base_turn1_calls = int(base.get("baseline_turn1_model_calls") or 0)
        current_total_calls = int(metrics["totals"]["model_calls"] or 0)
        current_turn1_calls = int(turn1_metrics.get("model_calls") or 0)
        add(
            f"{task}_total_model_calls_le_60pct_baseline",
            base_full_calls > 0 and current_total_calls <= 0.6 * base_full_calls,
            "修法目标",
            {
                "total_model_calls": current_total_calls,
                "baseline_full_two_turn_model_calls": base_full_calls,
                "threshold_60pct_full": round(0.6 * base_full_calls, 2),
                "turn1_model_calls": current_turn1_calls,
                "baseline_turn1_model_calls": base_turn1_calls,
                "threshold_60pct_turn1": round(0.6 * base_turn1_calls, 2),
                "segments_model_calls": [seg.get("model_calls") for seg in metrics["segments"]],
            },
        )
        task_metrics[task] = {
            "summary": summary,
            "metrics": metrics,
            "baseline": base,
        }

    # 4. LangGraph 本地服务路径（PE07）
    lg = read_json("PE07/langgraph_e2e_summary.json") or {}
    lg_turn1 = lg.get("turn1") or {}
    lg_turn2 = lg.get("turn2") or {}
    lg_t1_snapshot = lg_turn1.get("snapshot") or {}
    lg_t2_snapshot = lg_turn2.get("snapshot") or {}
    lg_reuse = lg_t2_snapshot.get("reuse") or {}
    lg_report1 = (lg_turn1.get("report_get") or {}).get("body") or {}
    lg_report1_body = lg_report1.get("report") or {}
    lg_report2 = (lg_turn2.get("report_get") or {}).get("body") or {}
    lg_report2_body = lg_report2.get("report") or {}
    lg_followup_meta = (((lg_turn1.get("followup") or {}).get("body") or {}).get("response") or {}).get("metadata") or {}
    lg_followup_text = (((lg_turn1.get("followup") or {}).get("body") or {}).get("response") or {}).get("content") or ""
    lg_t1_id = "plan101-pe07-lg-t1"
    add(
        "langgraph_turn1_contract",
        bool(lg)
        and int(lg_turn1.get("wall_sec") or 0) > 0
        and int(lg_turn1.get("report_chars") or 0) > 0
        and lg_turn1.get("snapshot_present") is True
        and (lg_turn1.get("snapshot_submit") or {}).get("body", {}).get("saved") is True
        and lg_report1_body.get("session_id") == "plan101-pe07-lg-session"
        and lg_followup_meta.get("task_memory_used") is True
        and bool(re.search(r"\[c?\d+", str(lg_followup_text))),
        "修法目标",
        {"turn1": {k: lg_turn1.get(k) for k in ("wall_sec", "report_chars", "snapshot_present", "snapshot", "snapshot_submit")}, "report_session": lg_report1_body.get("session_id"), "followup_meta": lg_followup_meta},
    )
    add(
        "langgraph_turn2_reuse_and_session",
        int(lg_turn2.get("report_chars") or 0) > 0
        and lg_turn2.get("snapshot_present") is True
        and lg_reuse.get("enabled") is True
        and str(lg_reuse.get("source_research_id") or "") == lg_t1_id
        and int(lg_reuse.get("skipped_retrieval_count") or 0) >= 1
        and lg_report2_body.get("session_id") == "plan101-pe07-lg-session"
        and lg_report2_body.get("parent_research_id") == lg_t1_id,
        "修法目标",
        {"turn2": {k: lg_turn2.get(k) for k in ("wall_sec", "report_chars", "snapshot_present", "snapshot_submit")}, "reuse_enabled": lg_reuse.get("enabled"), "skipped": lg_reuse.get("skipped_retrieval_count"), "report_session": lg_report2_body.get("session_id"), "report_parent": lg_report2_body.get("parent_research_id")},
    )
    cross = (lg.get("cross_session") or {}).get("body") or {}
    add(
        "langgraph_cross_session_isolated",
        bool(lg) and (lg.get("cross_session") or {}).get("status_code") == 200 and cross.get("reuse") is None,
        "防改坏",
        cross,
    )
    add(
        "langgraph_fact_check_metrics",
        bool(lg)
        and int(lg.get("fact_check_revision_count_from_log") or 0) <= 2
        and int(lg.get("fact_check_pass_count_from_log") or 0) >= 1
        and not (HERE / "PE07" / "langgraph_e2e_error.txt").exists(),
        "修法目标",
        {k: lg.get(k) for k in ("fact_check_revision_count_from_log", "fact_check_pass_count_from_log", "fact_check_rounds_from_log", "model_calls", "wall_sec", "model", "base_url")},
    )

    # 5. 普通报告路径
    ordinary = read_json("ordinary/ordinary_smoke_summary.json") or {}
    ordinary_snapshot = ordinary.get("snapshot") or {}
    add(
        "ordinary_path_no_regression",
        bool(ordinary)
        and int(ordinary.get("errors") or 0) == 0
        and int(ordinary.get("report_chars") or 0) > 0
        and ordinary.get("snapshot_present") is True
        and ordinary_snapshot.get("research_id") == "plan101-pe07-ordinary"
        and ordinary_snapshot.get("session_id") == "plan101-pe07-ordinary"
        and not ordinary_snapshot.get("parent_research_id"),
        "防改坏",
        ordinary,
    )

    total = len(checks)
    passed = sum(1 for item in checks if item["pass"])
    result = {
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "checks": checks,
        "task_metrics": task_metrics,
    }
    (HERE / "verify_result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({"total": total, "passed": passed, "failed": total - passed}, ensure_ascii=False))
    for item in checks:
        if not item["pass"]:
            print("FAIL:", item["check"])
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
