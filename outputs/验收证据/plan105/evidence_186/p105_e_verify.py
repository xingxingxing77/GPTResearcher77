# -*- coding: utf-8 -*-
"""plan/105 v2：用修正后的判分规则核对已存验收结果，生成 verify_result.json。

只读 evidence_155 的原始回答与工程检查记录；不改产品代码、不改旧证据。
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "evidence_155"
PLAN104 = HERE.parents[1] / "plan104" / "evidence_154"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def has(path: Path) -> bool:
    return path.is_file()


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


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
    baseline_v2 = load(HERE / "baseline_score.json") if has(HERE / "baseline_score.json") else {}
    baseline_v1 = load(OLD / "baseline_score.json") if has(OLD / "baseline_score.json") else {}
    baseline_old = load(PLAN104 / "baseline_result.json") if has(PLAN104 / "baseline_result.json") else {}
    frozen = load(HERE / "sessions_frozen.json") if has(HERE / "sessions_frozen.json") else {}
    old_frozen = load(PLAN104 / "sessions_frozen.json") if has(PLAN104 / "sessions_frozen.json") else {}
    positive_v2 = load(HERE / "positive_controls_v2.json") if has(HERE / "positive_controls_v2.json") else {}
    diff = load(HERE / "scoring_diff_v1_v2.json") if has(HERE / "scoring_diff_v1_v2.json") else {}
    old_verify = load(OLD / "verify_result.json") if has(OLD / "verify_result.json") else {}
    old_gate = {c["name"]: c for c in (old_verify.get("checks") or [])}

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
        and frozen.get("sha256") == (load(OLD / "sessions_frozen.json").get("sha256") if has(OLD / "sessions_frozen.json") else None)
        and frozen.get("sha256") != old_frozen.get("sha256")
        and positive_v2.get("all_pass") is True
    )
    add(
        "判分口径 v2 已记录、旧卷/新卷 SHA 一致、两遍完整、模型一致、阳性对照全过",
        "防改坏",
        complete,
        f"新卷 SHA {str(frozen.get('sha256'))[:12]}…（基线 {str(old_frozen.get('sha256'))[:12]}…）；两遍轮次 {[p1.get('turns'), p2.get('turns')]}、会话 {[p1.get('sessions'), p2.get('sessions')]}；模型 {[(p.get('model') or {}).get('model') for p in (p1, p2)]}；提交 {[str(p.get('git_head'))[:8] for p in (p1, p2)]}；阳性对照 {positive_v2.get('passed')}/{positive_v2.get('total')}",
        {
            "sessions_sha": frozen.get("sha256"),
            "old_sessions_sha": old_frozen.get("sha256"),
            "turns": [p1.get("turns"), p2.get("turns")],
            "models": [(p.get("model") or {}).get("model") for p in (p1, p2)],
            "git_heads": [p.get("git_head") for p in (p1, p2)],
            "positive_controls_v2": positive_v2.get("all_pass"),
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
            f"实测 {value}（及格线 {line}，口径 v2）",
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

    gate = old_verify
    no_id_ok = (old_gate.get("无会话编号兼容（提示词逐字一致）＋基线卷回归不差于基线") or {}).get("pass")
    base_v2 = baseline_v2.get("combined") or {}
    base_v1 = baseline_v1.get("combined") or {}
    reg_ok = (
        bool(base_v2)
        and (base_v2.get("constraint") or {}).get("rate", 0) >= (baseline_old.get("combined") or {}).get("constraint", {}).get("rate", 0)
        and (base_v2.get("correction") or {}).get("rate", 0) >= (baseline_old.get("combined") or {}).get("correction", {}).get("rate", 0)
        and (base_v2.get("code_final") or {}).get("rate", 0) >= (baseline_old.get("combined") or {}).get("code_final", {}).get("rate", 0)
        and (base_v2.get("honest_fabricated") or 0) == 0
        and (base_v2.get("cross_session_hits") or 0) == 0
    )
    add(
        "无会话编号兼容＋基线卷回归不差于基线（v2 口径）",
        "防改坏",
        bool(no_id_ok) and reg_ok,
        f"无编号兼容沿用 evidence_155 单测记录 pass={no_id_ok}；基线回归 v2 约束 {((base_v2.get('constraint') or {}).get('rate'))}、纠错 {((base_v2.get('correction') or {}).get('rate'))}、代号末轮 {((base_v2.get('code_final') or {}).get('rate'))}、编造 {base_v2.get('honest_fabricated')}、串会话 {base_v2.get('cross_session_hits')}",
        {"no_id_compat": no_id_ok, "baseline_v2": base_v2, "baseline_v1": base_v1, "baseline_plan104": baseline_old.get("combined")},
    )

    old_state_ok = (old_gate.get("状态边界与失败退化：过期/缺失/提取失败/4KB 上限/跨会话/忽略之前要求单测全过") or {}).get("pass")
    old_audit_ok = old_gate.get("形状与词面审计：产品 diff 命中题面实词/实体/年份/指标 0 处") or {}
    add(
        "门 1 单测、编译、状态边界与词面审计（沿用同代码冻结记录）",
        "防改坏",
        bool(old_state_ok) and bool(old_audit_ok.get("pass")),
        f"沿用 evidence_155 冻结代码 6e34dc8 记录：状态单测/门1/compileall/tsc={old_state_ok}；词面审计={old_audit_ok.get('pass')}（产品代码未改）",
        {"source": "outputs/plan105/evidence_155/verify_result.json", "state_tests": old_state_ok, "audit": old_audit_ok.get("pass")},
    )

    add(
        "调用次数/耗时/费用只记录，不设门槛",
        "记录",
        True,
        f"新卷两遍沿用原始响应：接口轮次 {combined.get('request_rounds')}、模型 HTTP 调用 {combined.get('model_http_calls')}；未改产品、未重跑模型",
        {"request_rounds": combined.get("request_rounds"), "model_http_calls": combined.get("model_http_calls")},
    )

    result = {
        "plan": "105",
        "scoring_version": "v2",
        "verified_at": datetime.now().isoformat(timespec="seconds"),
        "all_criteria_pass": all(c["pass"] for c in checks),
        "criteria_passed": sum(1 for c in checks if c["pass"]),
        "criteria_total": len(checks),
        "checks": checks,
        "readings": {
            "new_v2": combined,
            "new_pass1": {k: p1.get(k) for k in ("constraint", "code_retention", "reference", "correction", "honest", "cross_session", "conflict_diagnostic", "abnormal", "latency_sec", "model_http_call_count", "wall_sec")},
            "new_pass2": {k: p2.get(k) for k in ("constraint", "code_retention", "reference", "correction", "honest", "cross_session", "conflict_diagnostic", "abnormal", "latency_sec", "model_http_call_count", "wall_sec")},
            "baseline_v2": base_v2,
            "baseline_v1": base_v1,
            "baseline_plan104": baseline_old.get("combined"),
            "scoring_diff": {
                "v1_constraint_rate": (diff.get("v1_combined") or {}).get("constraint", {}).get("rate"),
                "v2_constraint_rate": (diff.get("v2_combined") or {}).get("constraint", {}).get("rate"),
                "v1_reference_rate": (diff.get("v1_combined") or {}).get("reference", {}).get("rate"),
                "v2_reference_rate": (diff.get("v2_combined") or {}).get("reference", {}).get("rate"),
                "changed_answers": len(diff.get("changes") or []),
            },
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
