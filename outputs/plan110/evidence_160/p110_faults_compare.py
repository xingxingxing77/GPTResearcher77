# -*- coding: utf-8 -*-
"""plan/110 受控故障六项预期比对（§8.4）。"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load(phase: str) -> dict:
    return json.loads((HERE / f"controlled_faults_{phase}.json").read_text(encoding="utf-8"))


def _res(doc: dict, scenario: str) -> dict:
    return (doc["scenarios"].get(scenario) or {}).get("result") or {}


def _first_gap_entry(result: dict) -> dict | None:
    for row in result.get("sub_queries") or []:
        if "化学漂白" in row.get("text", "") and "蜡布" not in row.get("text", ""):
            return row
    rows = result.get("sub_queries") or []
    return rows[0] if rows else None


def _base_stats(result: dict) -> dict:
    t = result.get("triggers") or {}
    return {
        "zero_reason_distribution": result.get("zero_reason_distribution"),
        "retry_executed_count": t.get("retry_executed_count"),
        "variant_triggered": t.get("variant_triggered"),
        "semantic_recovered_count": t.get("semantic_recovered_count"),
        "llm_rewrite_attempted_count": t.get("llm_rewrite_attempted_count"),
        "warnings": len(result.get("warnings") or []),
        "retrieval_errors": result.get("retrieval_errors"),
        "memory_error_lines": result.get("memory_error_lines"),
    }


def main() -> int:
    before = _load("before")
    after = _load("after")
    checks: list[dict] = []

    def add(name: str, passed: bool, expected: str, actual) -> None:
        checks.append({"check": name, "pass": bool(passed), "expected": expected, "actual": actual})

    # 1 缺密钥
    r = _res(after, "key_missing")
    t = r.get("triggers") or {}
    rows = r.get("sub_queries") or []
    warn_steps = [w.get("step") for w in (r.get("warnings") or [])]
    warn_msgs = [w.get("message") for w in (r.get("warnings") or [])]
    add(
        "key_missing_zero_reason_not_configured",
        bool(rows) and all(x.get("zero_reason") == "not_configured" for x in rows),
        "所有子查询 zero_reason=not_configured",
        [x.get("zero_reason") for x in rows],
    )
    add(
        "key_missing_no_recovery_triggers",
        not t.get("retry_executed_count")
        and not t.get("variant_triggered")
        and not t.get("semantic_recovered_count")
        and not t.get("llm_rewrite_attempted_count"),
        "五道补查触发 0 次",
        {
            "retry": t.get("retry_executed_count"),
            "variant": t.get("variant_triggered"),
            "semantic": t.get("semantic_recovered_count"),
            "rewrite": t.get("llm_rewrite_attempted_count"),
        },
    )
    add(
        "key_missing_warning_once",
        len(r.get("warnings") or []) == 1
        and warn_steps == ["retriever_not_configured"]
        and "TAVILY_API_KEY" in (warn_msgs[0] if warn_msgs else ""),
        "1 条 retriever_not_configured 警告（含缺 TAVILY_API_KEY）",
        {"count": len(warn_msgs), "steps": warn_steps, "message": warn_msgs[:1]},
    )
    add(
        "key_missing_report_honest",
        bool((r.get("report") or {}).get("refused")),
        "无来源时报告如实拒答说明",
        r.get("report"),
    )

    # 2 接口空结果
    r = _res(after, "empty")
    t = r.get("triggers") or {}
    gap = _first_gap_entry(r) or {}
    add(
        "empty_first_gap_no_evidence",
        gap.get("zero_reason") == "no_evidence",
        "第一个子查询 zero_reason=no_evidence",
        {"text": gap.get("text"), "zero_reason": gap.get("zero_reason")},
    )
    add(
        "empty_variant_triggered",
        bool(t.get("variant_triggered")) and bool(t.get("variant_queries")),
        "查询变体补查至少 1 次且 variant_queries 非空",
        {"variant_triggered": t.get("variant_triggered"), "variant_queries": t.get("variant_queries")},
    )

    # 3 接口 500
    r = _res(after, "http500")
    t = r.get("triggers") or {}
    gap = _first_gap_entry(r) or {}
    add(
        "http500_first_gap_retrieval_error",
        gap.get("zero_reason") == "retrieval_error",
        "第一个子查询 zero_reason=retrieval_error",
        {"zero_reason": gap.get("zero_reason")},
    )
    add(
        "http500_retry_triggered",
        (t.get("retry_executed_count") or 0) >= 1,
        "失败重试至少 1 次",
        t.get("retry_executed_count"),
    )
    add(
        "http500_retrieval_errors",
        "HTTP500" in (r.get("retrieval_errors") or []),
        "retrieval_errors 含 HTTP500",
        r.get("retrieval_errors"),
    )

    # 4 接口 429
    r = _res(after, "http429")
    t = r.get("triggers") or {}
    gap = _first_gap_entry(r) or {}
    statuses = [x.get("status") for x in (r.get("tool_result_statuses") or [])]
    add(
        "http429_first_gap_retrieval_error",
        gap.get("zero_reason") == "retrieval_error",
        "第一个子查询 zero_reason=retrieval_error",
        {"zero_reason": gap.get("zero_reason")},
    )
    add(
        "http429_tool_status_rate_limited",
        "rate_limited" in statuses,
        "tool.result 结局状态含 rate_limited",
        statuses,
    )
    add(
        "http429_retry_triggered",
        (t.get("retry_executed_count") or 0) >= 1,
        "失败重试至少 1 次",
        t.get("retry_executed_count"),
    )

    # 5 一切正常
    r = _res(after, "normal")
    t = r.get("triggers") or {}
    rows = r.get("sub_queries") or []
    add(
        "normal_all_covered",
        bool(rows) and all(not x.get("zero_reason") for x in rows),
        "所有子查询无缺口原因",
        [x.get("zero_reason") for x in rows],
    )
    add(
        "normal_no_triggers",
        not t.get("retry_executed_count")
        and not t.get("variant_triggered")
        and not t.get("semantic_recovered_count")
        and not t.get("llm_rewrite_attempted_count")
        and not (r.get("warnings") or []),
        "无补查触发、无警告",
        {"triggers": t, "warnings": len(r.get("warnings") or [])},
    )

    # 6 自定义检索器路径：改动前后一致
    b = _res(before, "custom")
    a = _res(after, "custom")
    b_core = [
        (x.get("text"), x.get("status"), x.get("attempts"), x.get("zero_reason"), x.get("variant_queries"), x.get("retrieval_errors"), x.get("recovered_by"))
        for x in (b.get("sub_queries") or [])
    ]
    a_core = [
        (x.get("text"), x.get("status"), x.get("attempts"), x.get("zero_reason"), x.get("variant_queries"), x.get("retrieval_errors"), x.get("recovered_by"))
        for x in (a.get("sub_queries") or [])
    ]
    b_tr = {
        k: (b.get("triggers") or {}).get(k)
        for k in ("retry_executed_count", "variant_triggered", "semantic_recovered_count", "llm_rewrite_attempted_count")
    }
    a_tr = {
        k: (a.get("triggers") or {}).get(k)
        for k in ("retry_executed_count", "variant_triggered", "semantic_recovered_count", "llm_rewrite_attempted_count")
    }
    add(
        "custom_before_after_identical",
        b_core == a_core and b_tr == a_tr and (b.get("zero_reason_distribution") == a.get("zero_reason_distribution")),
        "改动前/后子查询账本与补查触发一致",
        {"before": b_core, "after": a_core, "triggers_before": b_tr, "triggers_after": a_tr},
    )

    # 改动前基线记录（计划 §8.4 注：空结果 unknown、补查 0 次）
    baseline = {
        sc: _base_stats(_res(before, sc))
        for sc in ("key_missing", "empty", "http500", "http429", "normal", "custom")
    }
    after_stats = {
        sc: _base_stats(_res(after, sc))
        for sc in ("key_missing", "empty", "http500", "http429", "normal", "custom")
    }
    out = {
        "checked_at": "2026-12-21",
        "before_commit": before.get("commit"),
        "after_commit": after.get("commit"),
        "harness_note": "受控故障为构造/替身：LLM/抓取/嵌入确定性替身；检索器、适配器、执行器、账本、补查循环为真实产品代码",
        "checks": checks,
        "all_passed": all(c["pass"] for c in checks),
        "before_baseline": baseline,
        "after_stats": after_stats,
    }
    (HERE / "controlled_faults_comparison.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({"all_passed": out["all_passed"], "failed": [c["check"] for c in checks if not c["pass"]]}, ensure_ascii=False))
    return 0 if out["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
