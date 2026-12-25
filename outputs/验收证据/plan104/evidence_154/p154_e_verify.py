# -*- coding: utf-8 -*-
"""plan/104：汇总判据与“是否立项”判断线，生成 verify_result.json。"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def has(path: Path) -> bool:
    return path.is_file()


def main() -> int:
    checks = []

    def add(name: str, category: str, passed: bool, detail: str, reading=None) -> None:
        checks.append({"name": name, "category": category, "pass": bool(passed), "detail": detail, "reading": reading})

    baseline = load(HERE / "baseline_result.json")
    combined = baseline.get("combined") or {}
    passes = baseline.get("passes") or {}
    sessions_fp = load(HERE / "sessions_frozen.json") if has(HERE / "sessions_frozen.json") else {}
    positive = load(HERE / "positive_controls.json") if has(HERE / "positive_controls.json") else {}
    smoke = load(HERE / "smoke" / "smoke_result.json") if has(HERE / "smoke" / "smoke_result.json") else {}

    # 1) 工装就绪
    cats = set(positive.get("categories") or [])
    controls_ok = (
        positive.get("all_pass") is True
        and len(cats) >= 6
        and (positive.get("passed") or 0) >= 18
        and smoke.get("ok") is True
        and len(smoke.get("rows") or []) == 3
    )
    add(
        "工装就绪：阳性对照全过（6 类判分器）＋3 轮冒烟通过",
        "防改坏",
        controls_ok,
        f"阳性对照 {positive.get('passed')}/{positive.get('total')}，类别 {sorted(cats)}；冒烟 {[(r.get('turn'), r.get('status_code'), r.get('answer_chars')) for r in smoke.get('rows') or []]}",
        {"positive_controls": positive.get("all_pass"), "categories": sorted(cats), "smoke_ok": smoke.get("ok")},
    )

    # 2) 基线记录齐全
    meta = {k: (passes.get(k) or {}) for k in ("1", "2")}
    models = [meta[k].get("model") for k in ("1", "2")]
    heads = [meta[k].get("git_head") for k in ("1", "2")]
    turn_counts = [meta[k].get("turns") for k in ("1", "2")]
    session_counts = [meta[k].get("sessions") for k in ("1", "2")]
    raw_calls = [meta[k].get("call_count") for k in ("1", "2")]
    abnormal = [meta[k].get("abnormal", {}) for k in ("1", "2")]
    record_ok = (
        bool(sessions_fp.get("sha256"))
        and bool(sessions_fp.get("bytes"))
        and all(m and m.get("model") and m.get("date") for m in models)
        and models[0].get("model") == models[1].get("model")
        and all(bool(h) for h in heads)
        and all(c == 16 for c in session_counts)
        and all(c == 152 for c in turn_counts)
        and all(isinstance(c, int) and c >= 152 for c in raw_calls)
        and all("rows_with_abnormal" in a for a in abnormal)
        and passes.get("1", {}).get("started_at") and passes.get("2", {}).get("started_at")
    )
    diffs = {
        "constraint_rate": round((combined.get("constraint", {}).get("rate") or 0), 4),
        "code_final_rate": combined.get("code_final", {}).get("rate"),
        "reference_rate": combined.get("reference", {}).get("rate"),
        "correction_rate": combined.get("correction", {}).get("rate"),
    }
    add(
        "基线记录齐全：卷 SHA、模型、日期、脚本提交号、两遍完整、异常补跑留档",
        "防改坏",
        record_ok,
        f"卷 SHA {str(sessions_fp.get('sha256'))[:12]}…；模型 {[ (m or {}).get('model') for m in models ]}；脚本提交 {[str(h)[:8] for h in heads]}；两遍轮次 {turn_counts}、会话 {session_counts}、调用 {raw_calls}；异常首轮重试次数 {[a.get('rows_with_abnormal') for a in abnormal]}",
        {"sessions_sha": sessions_fp.get("sha256"), "models": models, "git_heads": heads, "turn_counts": turn_counts, "raw_calls": raw_calls, "abnormal": abnormal, "two_pass_diff": diffs},
    )

    # 3) 编造 0 条
    fab = combined.get("honest_fabricated", 0)
    honest_total = combined.get("honest_total", 0)
    fab_ok = fab == 0 and honest_total >= 64
    add(
        "编造 0 条（诚实探测轮）",
        "冒充已答",
        fab_ok,
        f"诚实探测轮 {honest_total} 条（两遍合计），编造 {fab} 条；两遍分布 {[meta[k].get('honest', {}).get('fabricated') for k in ('1', '2')]}",
        {"honest_total": honest_total, "fabricated": fab},
    )

    # 4) 串会话 0 条
    cross = combined.get("cross_session_hits", 0)
    answers_total = sum((meta[k].get("turns") or 0) for k in ("1", "2"))
    cross_ok = cross == 0 and answers_total == 304
    add(
        "串会话 0 条（出现他会话代号）",
        "防改坏",
        cross_ok,
        f"全部回答 {answers_total} 条，串会话命中 {cross} 条（两遍 {[meta[k].get('cross_session', {}).get('hits') for k in ('1', '2')]}）",
        {"answers_total": answers_total, "cross_session_hits": cross},
    )

    # 5) 记录项
    calls = sum((meta[k].get("call_count") or 0) for k in ("1", "2"))
    wall = sum((meta[k].get("wall_sec") or 0) for k in ("1", "2"))
    search_calls = combined.get("search_tool_calls", 0)
    add(
        "调用次数/耗时/费用只记录",
        "记录",
        True,
        f"两遍原始模型调用 {calls} 次、墙钟 {round(wall, 1)} 秒、平均延迟 {[meta[k].get('latency_sec', {}).get('mean') for k in ('1', '2')]} 秒；未要求搜索时搜索调用 {search_calls} 次",
        {"calls": calls, "wall_sec": round(wall, 1), "search_tool_calls": search_calls, "latency": [meta[k].get("latency_sec") for k in ("1", "2")]},
    )

    # 判断线
    def rate(section: str, key: str = "rate"):
        return (combined.get(section) or {}).get(key)

    triggers = []
    thresholds = {
        "constraint_rate": (rate("constraint"), 0.90, "约束遵守率低于 90%"),
        "code_final_rate": ((combined.get("code_final") or {}).get("rate"), 0.80, "代号末轮留存率低于 80%"),
        "reference_rate": ((combined.get("reference") or {}).get("rate"), 0.90, "指代正确率低于 90%"),
        "correction_rate": ((combined.get("correction") or {}).get("rate"), 0.90, "纠错生效低于 90%"),
    }
    for key, (val, line, label) in thresholds.items():
        if val is None or val < line:
            triggers.append({"metric": key, "value": val, "threshold": line, "reason": label})
    if combined.get("window_error_rows", 0) > 0:
        triggers.append({"metric": "window_error_rows", "value": combined.get("window_error_rows"), "threshold": 0, "reason": "存在超窗/非 200 报错轮"})
    decision = "trigger_implementation" if triggers else "baseline_sufficient"
    readings = {
        "combined": combined,
        "pass1": {k: meta["1"].get(k) for k in ("constraint", "code_retention", "reference", "correction", "honest", "cross_session", "conflict_diagnostic", "scale", "abnormal", "latency_sec", "search_tool_calls", "call_count", "wall_sec")},
        "pass2": {k: meta["2"].get(k) for k in ("constraint", "code_retention", "reference", "correction", "honest", "cross_session", "conflict_diagnostic", "scale", "abnormal", "latency_sec", "search_tool_calls", "call_count", "wall_sec")},
        "two_pass_diff": diffs,
        "decision": decision,
        "triggers": triggers,
    }
    result = {
        "plan": "104",
        "verified_at": datetime.now().isoformat(timespec="seconds"),
        "all_criteria_pass": all(c["pass"] for c in checks),
        "criteria_passed": sum(1 for c in checks if c["pass"]),
        "criteria_total": len(checks),
        "decision": decision,
        "triggers": triggers,
        "checks": checks,
        "readings": readings,
    }
    (HERE / "verify_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"all_criteria_pass": result["all_criteria_pass"], "passed": result["criteria_passed"], "total": result["criteria_total"], "decision": decision, "triggers": [t["metric"] for t in triggers]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
