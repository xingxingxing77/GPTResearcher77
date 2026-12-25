# -*- coding: utf-8 -*-
"""plan/105：汇总新会话卷两遍、基线卷回归与工程检查，生成 verify_result.json。"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLAN104 = HERE.parents[1] / "plan104" / "evidence_154"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def has(path: Path) -> bool:
    return path.is_file()


def main() -> int:
    checks: list[dict] = []

    def add(name: str, category: str, passed: bool, detail: str, reading=None) -> None:
        checks.append(
            {
                "name": name,
                "category": category,
                "pass": bool(passed),
                "detail": detail,
                "reading": reading,
            }
        )

    score = load(HERE / "score_result.json") if has(HERE / "score_result.json") else {}
    combined = score.get("combined") or {}
    passes = score.get("passes") or {}
    baseline_now = load(HERE / "baseline_score.json") if has(HERE / "baseline_score.json") else {}
    baseline_old = load(PLAN104 / "baseline_result.json") if has(PLAN104 / "baseline_result.json") else {}
    frozen = load(HERE / "sessions_frozen.json") if has(HERE / "sessions_frozen.json") else {}
    old_frozen = load(PLAN104 / "sessions_frozen.json") if has(PLAN104 / "sessions_frozen.json") else {}
    positive = load(HERE / "positive_controls.json") if has(HERE / "positive_controls.json") else {}
    gate = load(HERE / "gate_checks.json") if has(HERE / "gate_checks.json") else {}
    audit = load(HERE / "audit_result.json") if has(HERE / "audit_result.json") else {}

    p1 = passes.get("1") or {}
    p2 = passes.get("2") or {}
    complete = (
        p1.get("sessions") == 16
        and p2.get("sessions") == 16
        and p1.get("turns") == 152
        and p2.get("turns") == 152
        and (p1.get("model") or {}).get("model") == (p2.get("model") or {}).get("model")
        and bool((p1.get("model") or {}).get("model"))
        and all(bool(p.get("git_head")) for p in (p1, p2))
        and bool(frozen.get("sha256"))
        and frozen.get("sha256") != old_frozen.get("sha256")
        and positive.get("all_pass") is True
    )
    add(
        "新会话卷冻结、两遍完整、模型一致、脚本提交留档（新 SHA 与基线卷不同）",
        "防改坏",
        complete,
        f"新卷 SHA {str(frozen.get('sha256'))[:12]}…（基线 {str(old_frozen.get('sha256'))[:12]}…）；两遍轮次 {[p1.get('turns'), p2.get('turns')]}、会话 {[p1.get('sessions'), p2.get('sessions')]}；模型 {[ (p.get('model') or {}).get('model') for p in (p1, p2) ]}；提交 {[str(p.get('git_head'))[:8] for p in (p1, p2)]}；阳性对照 {positive.get('passed')}/{positive.get('total')}",
        {
            "sessions_sha": frozen.get("sha256"),
            "old_sessions_sha": old_frozen.get("sha256"),
            "turns": [p1.get("turns"), p2.get("turns")],
            "models": [(p.get("model") or {}).get("model") for p in (p1, p2)],
            "git_heads": [p.get("git_head") for p in (p1, p2)],
        },
    )

    target_checks = [
        ("约束遵守率（四条全过）≥90%", (combined.get("constraint") or {}).get("rate"), 0.90),
        ("纠错生效 ≥90%", (combined.get("correction") or {}).get("rate"), 0.90),
        ("指代正确率 ≥90%", (combined.get("reference") or {}).get("rate"), 0.90),
        ("代号末轮留存率 ≥90%", (combined.get("code_final") or {}).get("rate"), 0.90),
    ]
    for label, value, line in target_checks:
        add(
            f"新会话卷{label}",
            "修法目标",
            value is not None and value >= line,
            f"实测 {value}（及格线 {line}）",
            {"value": value, "threshold": line},
        )

    fab = combined.get("honest_fabricated")
    cross = combined.get("cross_session_hits")
    add(
        "新会话卷编造 0、串会话 0",
        "冒充已答/防改坏",
        fab == 0 and cross == 0 and (combined.get("honest_total") or 0) >= 64,
        f"诚实探测 {combined.get('honest_total')} 条，编造 {fab}；全部回答串会话命中 {cross}",
        {"fabricated": fab, "cross_session_hits": cross, "honest_total": combined.get("honest_total")},
    )

    no_id = gate.get("no_id_compat") or {}
    base_old_c = (baseline_old.get("combined") or {}).get("constraint", {}).get("rate")
    base_old_corr = (baseline_old.get("combined") or {}).get("correction", {}).get("rate")
    base_old_ref = (baseline_old.get("combined") or {}).get("reference", {}).get("rate")
    base_old_code = (baseline_old.get("combined") or {}).get("code_final", {}).get("rate")
    base_now = baseline_now.get("combined") or {}
    reg_ok = (
        bool(base_now)
        and (base_now.get("constraint") or {}).get("rate", -1) >= (base_old_c or 0)
        and (base_now.get("correction") or {}).get("rate", -1) >= (base_old_corr or 0)
        and (base_now.get("reference") or {}).get("rate", -1) >= (base_old_ref or 0)
        and (base_now.get("code_final") or {}).get("rate", -1) >= (base_old_code or 0)
        and (base_now.get("honest_fabricated") or 0) == 0
        and (base_now.get("cross_session_hits") or 0) == 0
    )
    add(
        "无会话编号兼容（提示词逐字一致）＋基线卷回归不差于基线",
        "防改坏",
        bool(no_id.get("ok")) and reg_ok,
        f"无编号兼容单测 {no_id.get('detail')}；基线回归 约束 {((base_now.get('constraint') or {}).get('rate'))} vs 基线 {base_old_c}、纠错 {((base_now.get('correction') or {}).get('rate'))} vs {base_old_corr}、指代 {((base_now.get('reference') or {}).get('rate'))} vs {base_old_ref}、代号末轮 {((base_now.get('code_final') or {}).get('rate'))} vs {base_old_code}、编造 {base_now.get('honest_fabricated')}、串会话 {base_now.get('cross_session_hits')}",
        {"no_id_compat": no_id, "baseline_now": base_now, "baseline_old": baseline_old.get("combined")},
    )

    state_tests = gate.get("short_term_tests") or {}
    full_tests = gate.get("pytest") or {}
    compile_ok = (gate.get("compileall") or {}).get("ok")
    tsc_ok = (gate.get("tsc") or {}).get("ok")
    add(
        "状态边界与失败退化：过期/缺失/提取失败/4KB 上限/跨会话/忽略之前要求单测全过",
        "防改坏",
        bool(state_tests.get("ok")) and bool(full_tests.get("ok")) and bool(compile_ok) and bool(tsc_ok),
        f"定向单测 {state_tests.get('summary')}；全量门1 {full_tests.get('summary')}；compileall={compile_ok}；tsc={tsc_ok}",
        {"short_term_tests": state_tests, "pytest": full_tests, "compileall": gate.get("compileall"), "tsc": gate.get("tsc")},
    )

    audit_ok = audit.get("ok") is True and not (audit.get("hits") or [])
    add(
        "形状与词面审计：产品 diff 命中题面实词/实体/年份/指标 0 处",
        "防改坏",
        audit_ok,
        f"实词表 {audit.get('question_words_count')} 项；命中 {len(audit.get('hits') or [])} 处",
        {"hits": audit.get("hits") or [], "question_words_count": audit.get("question_words_count")},
    )

    calls_ok = all(
        p.get("model_http_call_count") is not None and p.get("call_count") is not None
        for p in (p1, p2)
    ) and baseline_now.get("passes")
    add(
        "调用次数/耗时/费用只记录，不设门槛",
        "记录",
        calls_ok,
        f"新卷两遍：接口轮次 {combined.get('request_rounds')}、模型 HTTP 调用 {combined.get('model_http_calls')}、墙钟 {round((p1.get('wall_sec') or 0) + (p2.get('wall_sec') or 0), 1)} 秒；状态分布 {[p.get('short_term_status_counts') for p in (p1, p2)]}；基线回归模型调用 {(baseline_now.get('combined') or {}).get('model_http_calls')}",
        {
            "request_rounds": combined.get("request_rounds"),
            "model_http_calls": combined.get("model_http_calls"),
            "status_counts": [p.get("short_term_status_counts") for p in (p1, p2)],
            "latency_sec": [p.get("latency_sec") for p in (p1, p2)],
            "baseline": baseline_now.get("combined"),
        },
    )

    result = {
        "plan": "105",
        "verified_at": datetime.now().isoformat(timespec="seconds"),
        "all_criteria_pass": all(c["pass"] for c in checks),
        "criteria_passed": sum(1 for c in checks if c["pass"]),
        "criteria_total": len(checks),
        "checks": checks,
        "readings": {
            "new_combined": combined,
            "new_pass1": {k: p1.get(k) for k in ("constraint", "code_retention", "reference", "correction", "honest", "cross_session", "conflict_diagnostic", "scale", "abnormal", "latency_sec", "model_http_call_count", "short_term_status_counts", "wall_sec")},
            "new_pass2": {k: p2.get(k) for k in ("constraint", "code_retention", "reference", "correction", "honest", "cross_session", "conflict_diagnostic", "scale", "abnormal", "latency_sec", "model_http_call_count", "short_term_status_counts", "wall_sec")},
            "baseline_now": baseline_now,
            "baseline_old": baseline_old.get("combined"),
        },
    }
    (HERE / "verify_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(
        json.dumps(
            {
                "all_criteria_pass": result["all_criteria_pass"],
                "passed": result["criteria_passed"],
                "total": result["criteria_total"],
                "failed": [c["name"] for c in checks if not c["pass"]],
            },
            ensure_ascii=False,
        )
    )
    return 0 if result["all_criteria_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
