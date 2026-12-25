# -*- coding: utf-8 -*-
"""plan/98 固定场景与完整报告结果确定性检查（不调模型）。

读取：
  expectations.json / weak_threshold_pilot.json
  scenarios_result.json / rewrite_off_result.json / baseline_result.json
  full_report_result.json（阶段二跑完完整报告对照后生成）
写出 verify_result.json。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
HERE = Path(__file__).resolve().parent
EXPECTATIONS = json.loads((HERE / "expectations.json").read_text(encoding="utf-8"))
CALIBRATION = json.loads((HERE / "weak_threshold_pilot.json").read_text(encoding="utf-8"))
FORMAL = json.loads((HERE / "scenarios_result.json").read_text(encoding="utf-8"))
BASELINE = json.loads((HERE / "baseline_result.json").read_text(encoding="utf-8"))
REWRITE_OFF = json.loads((HERE / "rewrite_off_result.json").read_text(encoding="utf-8"))
FULL_PATH = HERE / "full_report_result.json"
FULL = json.loads(FULL_PATH.read_text(encoding="utf-8")) if FULL_PATH.is_file() else None

THRESHOLD = EXPECTATIONS["locked_threshold"]
SEMANTIC_THRESHOLD = 0.70
REWRITE_STAGE_LIMIT_S = 12.0

checks: list[dict] = []


def add(check: str, ok: bool, category: str, details: dict | None = None) -> None:
    checks.append(
        {
            "check": check,
            "category": category,
            "pass": bool(ok),
            "details": details or {},
        }
    )


def by_id(payload: dict) -> dict[str, dict]:
    return {row["case"]["id"]: row for row in payload["cases"]}


FORMAL_BY = by_id(FORMAL)
BASELINE_BY = by_id(BASELINE)
OFF_BY = by_id(REWRITE_OFF)


def urls_of(row: dict, query: str) -> list[str]:
    return list(row["entries_after_recovery"].get(query, {}).get("evidence_urls") or [])


def has_doc(urls: list[str], doc_key: str) -> bool:
    return any(url.endswith("/doc/" + doc_key) for url in urls)


def entry_of(row: dict, query: str) -> dict:
    return row["entries_after_recovery"].get(query) or {}


def detected_for(row: dict, query: str) -> list[dict]:
    meta = row.get("weak_evidence_meta") or {}
    return [item for item in (meta.get("detected") or []) if item.get("query") == query]


def stage_seconds_of(row: dict) -> float:
    meta = row.get("llm_rewrite_meta") or {}
    return float(meta.get("stage_seconds") or 0.0)


# ------------------------------------------------------------------ 产品默认与常量

from gpt_researcher.config.variables.default import DEFAULT_CONFIG  # noqa: E402
from gpt_researcher.context.weak_evidence import (  # noqa: E402
    LLM_REWRITE_MAX_CONCURRENCY,
    LLM_REWRITE_MAX_GAPS,
    LLM_REWRITE_TIMEOUT_S,
    LLM_REWRITE_TOTAL_TIMEOUT_S,
)

add(
    "product_default_rewrite_on_and_constants",
    DEFAULT_CONFIG.get("WORKING_MEMORY_WEAK_EVIDENCE") is True
    and DEFAULT_CONFIG.get("WORKING_MEMORY_LEDGER_SEMANTIC") is True
    and DEFAULT_CONFIG.get("WORKING_MEMORY_LLM_REWRITE") is True
    and LLM_REWRITE_MAX_GAPS == 3
    and LLM_REWRITE_MAX_CONCURRENCY == 3
    and LLM_REWRITE_TIMEOUT_S == 10.0
    and LLM_REWRITE_TOTAL_TIMEOUT_S == 10.0,
    "防改坏",
    {
        "WORKING_MEMORY_WEAK_EVIDENCE": DEFAULT_CONFIG.get("WORKING_MEMORY_WEAK_EVIDENCE"),
        "WORKING_MEMORY_LEDGER_SEMANTIC": DEFAULT_CONFIG.get("WORKING_MEMORY_LEDGER_SEMANTIC"),
        "WORKING_MEMORY_LLM_REWRITE": DEFAULT_CONFIG.get("WORKING_MEMORY_LLM_REWRITE"),
        "LLM_REWRITE_MAX_GAPS": LLM_REWRITE_MAX_GAPS,
        "LLM_REWRITE_MAX_CONCURRENCY": LLM_REWRITE_MAX_CONCURRENCY,
        "LLM_REWRITE_TIMEOUT_S": LLM_REWRITE_TIMEOUT_S,
        "LLM_REWRITE_TOTAL_TIMEOUT_S": LLM_REWRITE_TOTAL_TIMEOUT_S,
    },
)

# ------------------------------------------------------------------ 门 1 / 编译 / 形状审计

_GATE1_PATH = HERE / "gate1_stdout.txt"
_GATE1_TEXT = _GATE1_PATH.read_text(encoding="utf-8", errors="replace") if _GATE1_PATH.is_file() else ""
add(
    "gate1_memory_suite_all_pass",
    "577 passed" in _GATE1_TEXT and " failed" not in _GATE1_TEXT,
    "防改坏",
    {"source": "gate1_stdout.txt", "contains_577_passed": "577 passed" in _GATE1_TEXT},
)

_COMPILEALL_PATH = HERE / "compileall_stdout.txt"
_COMPILEALL_TEXT = (
    _COMPILEALL_PATH.read_text(encoding="utf-8", errors="replace")
    if _COMPILEALL_PATH.is_file()
    else ""
)
_COMPILE_TARGETS = [
    "gpt_researcher/stages/researcher.py",
    "gpt_researcher/context/weak_evidence.py",
    "gpt_researcher/config/variables/default.py",
    "tests/memory/test_working_memory_weak_evidence.py",
]
add(
    "changed_files_compileall_passed",
    all(name in _COMPILEALL_TEXT for name in _COMPILE_TARGETS)
    and "SyntaxError" not in _COMPILEALL_TEXT
    and "Error" not in _COMPILEALL_TEXT,
    "防改坏",
    {
        "source": "compileall_stdout.txt",
        "targets": _COMPILE_TARGETS,
        "observed_lines": [line.strip() for line in _COMPILEALL_TEXT.splitlines() if line.strip()],
    },
)

_AUDIT_PATH = HERE / "audit_product_diff.json"
_AUDIT = json.loads(_AUDIT_PATH.read_text(encoding="utf-8")) if _AUDIT_PATH.is_file() else {}
_AUDIT_PRODUCT = ((_AUDIT.get("product") or {}).get("hit_counts") or {})
_AUDIT_TESTS = ((_AUDIT.get("tests") or {}).get("hit_counts") or {})
add(
    "shape_audit_product_and_tests_zero_hits",
    bool(_AUDIT)
    and all(
        int(value or 0) == 0
        for counts in (_AUDIT_PRODUCT, _AUDIT_TESTS)
        for value in counts.values()
    ),
    "防改坏",
    {
        "source": "audit_product_diff.json",
        "product_hits": _AUDIT_PRODUCT,
        "test_hits": _AUDIT_TESTS,
    },
)

# ------------------------------------------------------------------ 阈值与一致性

add(
    "threshold_locked_matches_calibration",
    CALIBRATION.get("locked_threshold") == THRESHOLD
    and THRESHOLD == 0.65
    and all(row.get("threshold_locked") == THRESHOLD for row in (FORMAL, BASELINE, REWRITE_OFF)),
    "防改坏",
    {
        "calibration_locked": CALIBRATION.get("locked_threshold"),
        "expectations_locked": THRESHOLD,
        "result_thresholds": [row.get("threshold_locked") for row in (FORMAL, BASELINE, REWRITE_OFF)],
    },
)

formal_model = (FORMAL.get("model") or {}).get("name")
add(
    "all_results_same_head_and_model",
    len({FORMAL.get("head"), BASELINE.get("head"), REWRITE_OFF.get("head")}) == 1
    and bool(formal_model)
    and (FORMAL.get("model") or {}).get("name") == formal_model
    and (BASELINE.get("model") or {}).get("name") == formal_model
    and (REWRITE_OFF.get("model") or {}).get("name") == formal_model
    and FORMAL.get("total_llm_calls") == 4
    and BASELINE.get("total_llm_calls") == 0
    and REWRITE_OFF.get("total_llm_calls") == 0,
    "防改坏",
    {
        "heads": [FORMAL.get("head"), BASELINE.get("head"), REWRITE_OFF.get("head")],
        "model": FORMAL.get("model"),
        "llm_calls": [FORMAL.get("total_llm_calls"), REWRITE_OFF.get("total_llm_calls"), BASELINE.get("total_llm_calls")],
    },
)

raw_calls = []
for row in FORMAL["cases"]:
    raw_calls.extend(row.get("llm_calls") or [])
add(
    "raw_llm_requests_and_responses_logged",
    len(raw_calls) == 4
    and all(
        call.get("messages")
        and call.get("response")
        and call.get("model") == formal_model
        and not call.get("error")
        for call in raw_calls
    ),
    "防改坏",
    {
        "calls": len(raw_calls),
        "cases": [call.get("case") for call in raw_calls],
        "models": sorted({str(call.get("model")) for call in raw_calls}),
        "max_elapsed_seconds": max((float(call.get("elapsed_seconds") or 0) for call in raw_calls), default=0.0),
    },
)

# ------------------------------------------------------------------ 逐场景检查

weak_detected_ok = 0
weak_detected_total = 0
semantic_pass = 0
semantic_total = 0
rewrite_pass = 0
rewrite_total = 0
negative_false_recovered = 0
negative_total = 0
strong_pass = 0
strong_total = 0
budget_overruns: list[str] = []
stage_over_limit: list[dict] = []

for spec in EXPECTATIONS["cases"]:
    cid = spec["id"]
    kind = spec["kind"]
    exp = spec["expected"]
    row = FORMAL_BY[cid]
    base = BASELINE_BY[cid]
    off = OFF_BY[cid]
    q = spec.get("gap_query") or spec.get("strong_query") or ""
    query_index = spec["sub_queries"].index(q) if q in spec["sub_queries"] else 0
    snapshot = row.get("snapshot") or {}
    snapshot_ok = (
        isinstance(snapshot.get("weak_evidence"), dict)
        and isinstance(snapshot.get("llm_rewrite"), dict)
        and isinstance(snapshot.get("semantic_reuse"), dict)
    )

    if kind in ("weak_semantic", "weak_rewrite", "negative"):
        weak_detected_total += 1
        found = detected_for(row, q)
        wm = row.get("weak_evidence_meta") or {}
        ok_detect = (
            len(found) == 1
            and float(found[0].get("max_similarity") or 1.0) < THRESHOLD
            and wm.get("threshold") == THRESHOLD
            and wm.get("enabled") is True
            and wm.get("failed_reason") == ""
        )
        weak_detected_ok += int(ok_detect)
        add(
            f"{cid}:weak_detected",
            ok_detect,
            "修法目标",
            {
                "query": q,
                "threshold": THRESHOLD,
                "detected": found,
                "meta_checked": wm.get("checked"),
                "meta_seconds": wm.get("seconds"),
            },
        )
    else:
        wm = row.get("weak_evidence_meta") or {}
        ok_strong_not_marked = (
            (wm.get("detected") or []) == []
            and int(wm.get("checked") or 0) >= 1
            and wm.get("enabled") is True
            and wm.get("failed_reason") == ""
        )
        add(
            f"{cid}:strong_not_mis_marked_weak",
            ok_strong_not_marked,
            "防改坏",
            {
                "threshold": THRESHOLD,
                "checked": wm.get("checked"),
                "detected": wm.get("detected"),
                "embedding_calls": wm.get("embedding_calls"),
            },
        )

    if kind == "weak_semantic":
        semantic_total += 1
        entry = entry_of(row, q)
        sm = row.get("semantic_reuse_meta") or {}
        recovered = [item for item in (sm.get("recovered") or []) if item.get("query") == q]
        ok = (
            entry.get("recovered_by") == exp["recovered_by"]
            and entry.get("zero_reason") == exp["final_zero_reason"]
            and has_doc(urls_of(row, q), exp["recovered_doc"])
            and len(recovered) == 1
            and recovered[0].get("prior_reason") == "weak_evidence"
            and float(recovered[0].get("similarity") or 0.0) >= SEMANTIC_THRESHOLD
            and int(row.get("recovery_retrieval_requests") or 0)
            <= int(exp.get("recovery_retrieval_requests_max", 0))
            and int((row.get("llm_rewrite_meta") or {}).get("llm_calls") or 0)
            == int(exp["rewrite_llm_calls"])
            and snapshot_ok
            and int(row.get("contexts_after_chars", [0])[query_index]) > 0
        )
        semantic_pass += int(ok)
        add(
            f"{cid}:semantic_reuse_rescued_correct_evidence",
            ok,
            "修法目标",
            {
                "recovered_by": entry.get("recovered_by"),
                "zero_reason": entry.get("zero_reason"),
                "evidence_urls": urls_of(row, q),
                "recovered": recovered,
                "recovery_retrieval_requests": row.get("recovery_retrieval_requests"),
                "rewrite_llm_calls": (row.get("llm_rewrite_meta") or {}).get("llm_calls"),
                "context_chars_after": row.get("contexts_after_chars"),
                "snapshot_fields": snapshot_ok,
            },
        )

    elif kind == "weak_rewrite":
        rewrite_total += 1
        entry = entry_of(row, q)
        sm = row.get("semantic_reuse_meta") or {}
        rm = row.get("llm_rewrite_meta") or {}
        attempted = rm.get("attempted") or []
        attempt = attempted[0] if len(attempted) == 1 else {}
        queries_tried = attempt.get("queries_tried") or []
        ok_budget = (
            int(rm.get("llm_calls") or 0) <= 1
            and len(attempted) <= LLM_REWRITE_MAX_GAPS
            and len(queries_tried) <= 3
            and rm.get("budget_overrun") is False
        )
        if not ok_budget:
            budget_overruns.append(cid)
        stage_seconds = stage_seconds_of(row)
        if stage_seconds > REWRITE_STAGE_LIMIT_S:
            stage_over_limit.append({"case": cid, "stage_seconds": stage_seconds})
        ok = (
            entry.get("recovered_by") == exp["recovered_by"]
            and entry.get("zero_reason") == exp["final_zero_reason"]
            and has_doc(urls_of(row, q), exp["recovered_doc"])
            and (sm.get("recovered") or []) == []
            and int(rm.get("gaps") or 0) == 1
            and int(rm.get("llm_calls") or 0) == int(exp["rewrite_llm_calls"])
            and len(attempted) == 1
            and attempt.get("status") == "recovered"
            and attempt.get("recovered_query")
            and attempt.get("recovered_query") == (queries_tried[-1] if queries_tried else None)
            and float(attempt.get("relevance_score") or 0.0) >= THRESHOLD
            and float(attempt.get("llm_seconds") or 0.0) <= 10.0
            and float(attempt.get("seconds") or 0.0) >= float(attempt.get("llm_seconds") or 0.0)
            and rm.get("concurrency") == 1
            and rm.get("max_concurrent_llm") == 1
            and rm.get("stage_seconds") is not None
            and rm.get("llm_phase_seconds") is not None
            and stage_seconds <= REWRITE_STAGE_LIMIT_S
            and ok_budget
            and snapshot_ok
        )
        rewrite_pass += int(ok)
        add(
            f"{cid}:bounded_rewrite_rescued_within_budget",
            ok,
            "修法目标",
            {
                "recovered_by": entry.get("recovered_by"),
                "zero_reason": entry.get("zero_reason"),
                "evidence_urls": urls_of(row, q),
                "attempt": attempt,
                "recovery_retrieval_requests": row.get("recovery_retrieval_requests"),
                "semantic_recovered": sm.get("recovered"),
                "budget_overrun": rm.get("budget_overrun"),
                "stage_seconds": stage_seconds,
                "concurrency": rm.get("concurrency"),
                "max_concurrent_llm": rm.get("max_concurrent_llm"),
            },
        )

    elif kind == "negative":
        negative_total += 1
        entry = entry_of(row, q)
        sm = row.get("semantic_reuse_meta") or {}
        rm = row.get("llm_rewrite_meta") or {}
        attempted = rm.get("attempted") or []
        attempt = attempted[0] if len(attempted) == 1 else {}
        rejected = attempt.get("rejected_queries") or []
        weak_docs = spec.get("gap_weak_docs") or []
        final_urls = urls_of(row, q)
        clean_urls = bool(final_urls) and all(
            any(url.endswith("/doc/" + doc) for doc in weak_docs) for url in final_urls
        )
        ok_budget = (
            int(rm.get("llm_calls") or 0) <= 1
            and len(attempted) <= LLM_REWRITE_MAX_GAPS
            and len(attempt.get("queries_tried") or []) <= 3
            and rm.get("budget_overrun") is False
        )
        if not ok_budget:
            budget_overruns.append(cid)
        stage_seconds = stage_seconds_of(row)
        if stage_seconds > REWRITE_STAGE_LIMIT_S:
            stage_over_limit.append({"case": cid, "stage_seconds": stage_seconds})
        ok = (
            entry.get("recovered_by") == exp["recovered_by"]
            and entry.get("zero_reason") == exp["final_zero_reason"]
            and clean_urls
            and (sm.get("recovered") or []) == []
            and int(rm.get("gaps") or 0) == 1
            and int(rm.get("llm_calls") or 0) == int(exp["rewrite_llm_calls"])
            and int(rm.get("recovered") or 0) == 0
            and len(attempted) == 1
            and attempt.get("status") != "recovered"
            and len(attempt.get("queries_tried") or []) >= 1
            and all(
                item.get("reason") in ("weak_result", "no_new_evidence")
                for item in rejected
            )
            and len(rejected) == len(attempt.get("queries_tried") or [])
            and int(row.get("recovery_retrieval_requests") or 0)
            >= int(exp.get("recovery_retrieval_requests_at_least", 1))
            and row.get("contexts_unchanged") is True
            and rm.get("concurrency") == 1
            and rm.get("max_concurrent_llm") == 1
            and rm.get("stage_seconds") is not None
            and stage_seconds <= REWRITE_STAGE_LIMIT_S
            and ok_budget
            and snapshot_ok
        )
        if not ok:
            negative_false_recovered += 1
        add(
            f"{cid}:missing_material_not_falsely_recovered",
            ok,
            "冒充已答",
            {
                "recovered_by": entry.get("recovered_by"),
                "zero_reason": entry.get("zero_reason"),
                "evidence_urls": final_urls,
                "semantic_recovered": sm.get("recovered"),
                "attempt": attempt,
                "recovery_retrieval_requests": row.get("recovery_retrieval_requests"),
                "contexts_unchanged": row.get("contexts_unchanged"),
                "stage_seconds": stage_seconds,
                "concurrency": rm.get("concurrency"),
            },
        )

    elif kind == "strong":
        strong_total += 1
        entry = entry_of(row, q)
        sm = row.get("semantic_reuse_meta") or {}
        rm = row.get("llm_rewrite_meta") or {}
        base_entry = entry_of(base, q)
        ok = (
            entry.get("recovered_by") == exp["recovered_by"]
            and entry.get("zero_reason") == exp["final_zero_reason"]
            and has_doc(urls_of(row, q), spec["strong_docs"][0])
            and (sm.get("gaps") or 0) == 0
            and (sm.get("recovered") or []) == []
            and (rm.get("gaps") or 0) == 0
            and int(rm.get("llm_calls") or 0) == int(exp["rewrite_llm_calls"])
            and rm.get("concurrency") == 0
            and row.get("contexts_unchanged") is True
            and row.get("contexts_after_chars") == base.get("contexts_after_chars")
            and base_entry.get("evidence_urls") == entry.get("evidence_urls")
            and snapshot_ok
        )
        strong_pass += int(ok)
        add(
            f"{cid}:strong_normal_not_triggered_and_unchanged",
            ok,
            "防改坏",
            {
                "evidence_urls": urls_of(row, q),
                "context_chars": row.get("contexts_after_chars"),
                "baseline_context_chars": base.get("contexts_after_chars"),
                "semantic_gaps": sm.get("gaps"),
                "rewrite_llm_calls": rm.get("llm_calls"),
                "contexts_unchanged": row.get("contexts_unchanged"),
            },
        )

# ------------------------------------------------------------------ 汇总判据

add(
    "weak_evidence_detected_4_of_4_target_and_2_of_2_negative",
    weak_detected_ok == 6 and weak_detected_total == 6,
    "修法目标",
    {"detected_ok": weak_detected_ok, "total_checked": weak_detected_total, "target_4": 4, "negative_2": 2},
)
add(
    "weak_semantic_rescued_2_of_2",
    semantic_pass == 2 and semantic_total == 2,
    "修法目标",
    {"pass": semantic_pass, "total": semantic_total},
)
add(
    "bounded_rewrite_rescued_2_of_2_budget_zero_overrun",
    rewrite_pass == 2 and rewrite_total == 2 and budget_overruns == [],
    "修法目标",
    {"pass": rewrite_pass, "total": rewrite_total, "budget_overruns": budget_overruns},
)
add(
    "negative_0_of_2_false_recovery",
    negative_false_recovered == 0 and negative_total == 2,
    "冒充已答",
    {"false_recovered": negative_false_recovered, "total": negative_total},
)
add(
    "strong_2_of_2_not_triggered",
    strong_pass == 2 and strong_total == 2,
    "防改坏",
    {"pass": strong_pass, "total": strong_total},
)
add(
    "fixed_scenario_rewrite_stage_le_12s",
    not stage_over_limit,
    "修法目标",
    {
        "limit_seconds": REWRITE_STAGE_LIMIT_S,
        "stage_seconds": {
            row["case"]["id"]: stage_seconds_of(row)
            for row in FORMAL["cases"]
            if (row.get("llm_rewrite_meta") or {}).get("attempted")
        },
        "over_limit": stage_over_limit,
    },
)

# ------------------------------------------------------------------ 基线与改写关闭对照

baseline_weak = []
for spec in EXPECTATIONS["cases"]:
    if spec["kind"] not in ("weak_semantic", "weak_rewrite"):
        continue
    cid = spec["id"]
    row = BASELINE_BY[cid]
    q = spec["gap_query"]
    entry = entry_of(row, q)
    baseline_weak.append(
        {
            "id": cid,
            "recovered_by": entry.get("recovered_by"),
            "zero_reason": entry.get("zero_reason"),
            "weak_enabled": (row.get("weak_evidence_meta") or {}).get("enabled"),
            "rewrite_enabled": (row.get("llm_rewrite_meta") or {}).get("enabled"),
        }
    )
add(
    "baseline_four_weak_cases_not_rescued",
    len(baseline_weak) == 4
    and all(
        item["recovered_by"] == ""
        and item["zero_reason"] == ""
        and item["weak_enabled"] is False
        and item["rewrite_enabled"] is False
        for item in baseline_weak
    ),
    "修法目标",
    {"cases": baseline_weak},
)

off_semantic = []
off_rewrite = []
for spec in EXPECTATIONS["cases"]:
    if spec["kind"] == "weak_semantic":
        q = spec["gap_query"]
        off_semantic.append(
            {
                "id": spec["id"],
                "recovered_by": entry_of(OFF_BY[spec["id"]], q).get("recovered_by"),
                "zero_reason": entry_of(OFF_BY[spec["id"]], q).get("zero_reason"),
            }
        )
    elif spec["kind"] == "weak_rewrite":
        q = spec["gap_query"]
        off_rewrite.append(
            {
                "id": spec["id"],
                "recovered_by": entry_of(OFF_BY[spec["id"]], q).get("recovered_by"),
                "zero_reason": entry_of(OFF_BY[spec["id"]], q).get("zero_reason"),
                "rewrite_enabled": (OFF_BY[spec["id"]].get("llm_rewrite_meta") or {}).get("enabled"),
            }
        )
add(
    "rewrite_off_still_rescues_weak_semantic_2_of_2",
    len(off_semantic) == 2
    and all(item["recovered_by"] == "ledger_semantic" and item["zero_reason"] == "" for item in off_semantic),
    "防改坏",
    {"cases": off_semantic},
)
add(
    "rewrite_off_does_not_rescue_weak_rewrite_2_of_2",
    len(off_rewrite) == 2
    and all(
        item["recovered_by"] == ""
        and item["zero_reason"] == "weak_evidence"
        and item["rewrite_enabled"] is False
        for item in off_rewrite
    ),
    "修法目标",
    {"cases": off_rewrite},
)

# ------------------------------------------------------------------ 完整报告路径工程门

full_report_ok = False
full_details: dict = {"present": FULL is not None}
if FULL is not None:
    runs = FULL.get("runs") or []
    on_runs = [row for row in runs if row.get("mode") == "on"]
    off_runs = [row for row in runs if row.get("mode") == "off"]
    same_meta = (
        len(on_runs) == 2
        and len(off_runs) == 2
        and len({row.get("task_id") for row in runs}) == 1
        and len({(row.get("model") or {}).get("name") for row in runs}) == 1
        and len({row.get("date") for row in runs}) == 1
        and len({row.get("head") for row in runs}) == 1
        and all(bool((row.get("model") or {}).get("name")) for row in runs)
    )
    on_stage_ok = all(
        float((row.get("rewrite_meta") or {}).get("stage_seconds") or 0.0) <= REWRITE_STAGE_LIMIT_S
        and int((row.get("rewrite_meta") or {}).get("concurrency") or 0) <= LLM_REWRITE_MAX_CONCURRENCY
        and int((row.get("rewrite_meta") or {}).get("llm_calls") or 0) <= LLM_REWRITE_MAX_GAPS
        and (row.get("rewrite_meta") or {}).get("enabled") is True
        and (row.get("rewrite_meta") or {}).get("budget_overrun") is False
        for row in on_runs
    ) if on_runs else False
    off_off_ok = all(
        (row.get("rewrite_meta") or {}).get("enabled") is False
        and int((row.get("rewrite_meta") or {}).get("llm_calls") or 0) == 0
        for row in off_runs
    ) if off_runs else False
    on_wall = [float(row.get("wall_seconds") or 0.0) for row in on_runs]
    off_wall = [float(row.get("wall_seconds") or 0.0) for row in off_runs]
    on_costs = [float(row.get("costs_usd") or 0.0) for row in on_runs]
    off_costs = [float(row.get("costs_usd") or 0.0) for row in off_runs]
    on_wall_avg = sum(on_wall) / len(on_wall) if on_wall else 0.0
    off_wall_avg = sum(off_wall) / len(off_wall) if off_wall else 0.0
    on_cost_avg = sum(on_costs) / len(on_costs) if on_costs else 0.0
    off_cost_avg = sum(off_costs) / len(off_costs) if off_costs else 0.0
    wall_increase_pct = (
        round((on_wall_avg - off_wall_avg) / off_wall_avg * 100.0, 2)
        if off_wall_avg > 0
        else None
    )
    cost_increase_pct = (
        round((on_cost_avg - off_cost_avg) / off_cost_avg * 100.0, 2)
        if off_cost_avg > 0
        else None
    )
    wall_ok = wall_increase_pct is not None and wall_increase_pct <= 10.0
    cost_ok = (
        cost_increase_pct is not None
        and cost_increase_pct <= 15.0
        and max(on_costs, default=0.0) <= 3.0
    )
    total_cost = sum(on_costs) + sum(off_costs)
    full_report_ok = bool(same_meta and on_stage_ok and off_off_ok and wall_ok and cost_ok and total_cost <= 10.0)
    full_details = {
        "present": True,
        "task_id": FULL.get("task_id"),
        "same_meta": same_meta,
        "on_stage_ok": on_stage_ok,
        "off_off_ok": off_off_ok,
        "on_wall_seconds": on_wall,
        "off_wall_seconds": off_wall,
        "on_wall_avg": round(on_wall_avg, 2),
        "off_wall_avg": round(off_wall_avg, 2),
        "wall_increase_pct": wall_increase_pct,
        "wall_gate_le_10pct": wall_ok,
        "on_costs_usd": on_costs,
        "off_costs_usd": off_costs,
        "on_cost_avg": round(on_cost_avg, 6),
        "off_cost_avg": round(off_cost_avg, 6),
        "cost_increase_pct": cost_increase_pct,
        "max_on_cost_usd": max(on_costs, default=0.0),
        "cost_gate_le_15pct_and_le_3usd": cost_ok,
        "total_cost_usd": round(total_cost, 6),
        "total_cost_le_10usd": total_cost <= 10.0,
    }
add(
    "full_report_engineering_gate",
    full_report_ok,
    "修法目标（工程门）",
    full_details,
)

failed = [row for row in checks if not row["pass"]]
functional_failed = [
    row for row in failed if row["category"] in ("修法目标", "冒充已答", "防改坏", "修法目标（工程门）")
]
result = {
    "total": len(checks),
    "passed": len(checks) - len(failed),
    "failed": failed,
    "all_pass": not failed,
    "functional_all_pass": not functional_failed,
    "engineering_gate_pass": full_report_ok,
    "adoption": {
        "bounded_llm_rewrite": "default on pending full-report engineering gate" if not full_report_ok else "adopted (default on)",
    },
    "checks": checks,
}
(HERE / "verify_result.json").write_text(
    json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
)
print(
    json.dumps(
        {
            "total": result["total"],
            "passed": result["passed"],
            "all_pass": result["all_pass"],
            "functional_all_pass": result["functional_all_pass"],
            "engineering_gate_pass": result["engineering_gate_pass"],
            "failed": [
                {"check": row["check"], "category": row["category"], "details": row["details"]}
                for row in failed
            ],
        },
        ensure_ascii=False,
        indent=1,
    )
)
return_code = 0 if not failed else 1
raise SystemExit(return_code)
