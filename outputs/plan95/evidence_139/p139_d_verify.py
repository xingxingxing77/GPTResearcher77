# -*- coding: utf-8 -*-
"""plan/95 固定场景结果确定性检查（不调模型）。"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXPECTATIONS = json.loads((HERE / "expectations.json").read_text(encoding="utf-8"))
PILOT = json.loads((HERE / "threshold_pilot.json").read_text(encoding="utf-8"))


def main() -> int:
    formal = json.loads((HERE / "scenarios_result.json").read_text(encoding="utf-8"))
    baseline = json.loads((HERE / "baseline_result.json").read_text(encoding="utf-8"))
    formal_by_id = {row["case"]["id"]: row for row in formal["cases"]}
    baseline_by_id = {row["case"]["id"]: row for row in baseline["cases"]}
    checks: list[dict] = []

    checks.append(
        {
            "check": "threshold_locked_matches_pilot",
            "pass": PILOT.get("locked_threshold") == 0.70
            and EXPECTATIONS.get("locked_threshold") == 0.70,
            "details": {
                "pilot": PILOT.get("locked_threshold"),
                "expectations": EXPECTATIONS.get("locked_threshold"),
      },
        }
    )

    alias_pass = 0
    alias_total = 0
    neg_false_recoveries = 0
    neg_total = 0
    normal_pass = 0
    normal_total = 0
    embedding_calls_formal = 0
    baseline_alias_rescued = 0

    for spec in EXPECTATIONS["cases"]:
        case_id = spec["id"]
        row = formal_by_id.get(case_id) or {}
        meta = row.get("semantic_reuse_meta") or {}
        embedding_calls_formal += int(meta.get("embedding_calls") or 0)
        if spec["kind"] == "alias":
            alias_total += 1
            recovered = meta.get("recovered") or []
            target_urls = [
                f"/doc/{spec['task']}/{doc}" for doc in spec.get("target_docs") or []
            ]
            match_url = (
                bool(recovered)
                and len(recovered) == 1
                and any(str(recovered[0].get("url") or "").endswith(suffix) for suffix in target_urls)
            )
            ok = (
                row.get("recovered_by") == "ledger_semantic"
                and row.get("gap_zero_reason_after_l2") == ""
                and match_url
                and int(row.get("l2_retrieval_delta") or 0) == 0
                and bool(row.get("gap_context_after_l2"))
                and meta.get("failed_reason") == ""
                and meta.get("threshold") == 0.70
            )
            alias_pass += int(ok)
            checks.append(
                {
                    "case": case_id,
                    "kind": "alias",
                    "check": "alias_rescued_correct_evidence",
                    "pass": bool(ok),
                    "details": {
                        "recovered_by": row.get("recovered_by"),
                        "zero_after": row.get("gap_zero_reason_after_l2"),
                        "recovered": recovered,
                        "l2_retrieval_delta": row.get("l2_retrieval_delta"),
                        "context_chars": row.get("gap_context_chars_after_l2"),
                    },
                }
            )
            base = baseline_by_id.get(case_id) or {}
            if base.get("recovered_by") == "ledger_semantic":
                baseline_alias_rescued += 1
            checks.append(
                {
                    "case": case_id,
                    "kind": "alias",
                    "check": "baseline_without_l2_not_rescued",
                    "pass": base.get("recovered_by") != "ledger_semantic"
                    and base.get("gap_zero_reason_after_l2") == "no_evidence",
                }
            )
        elif spec["kind"] == "negative":
            neg_total += 1
            recovered = meta.get("recovered") or []
            ok = (
                not row.get("recovered_by")
                and row.get("gap_zero_reason_after_l2") == "no_evidence"
                and recovered == []
                and int(row.get("gap_context_chars_after_l2") or 0) == 0
                and int(row.get("l2_retrieval_delta") or 0) == 0
                and meta.get("failed_reason") == ""
            )
            if not ok:
                neg_false_recoveries += 1
            checks.append(
                {
                    "case": case_id,
                    "kind": "negative",
                    "check": "missing_material_not_falsely_recovered",
                    "pass": bool(ok),
                    "details": {
                        "recovered_by": row.get("recovered_by"),
                        "zero_after": row.get("gap_zero_reason_after_l2"),
                        "recovered": recovered,
                        "context_chars": row.get("gap_context_chars_after_l2"),
                    },
                }
            )
        elif spec["kind"] == "normal":
            normal_total += 1
            ok = (
                meta.get("gaps") == 0
                and meta.get("embedding_calls") == 0
                and meta.get("embedded_texts") == 0
                and (meta.get("recovered") or []) == []
                and row.get("contexts_unchanged") is True
                and row.get("normal_context_nonempty") is True
                and int(row.get("l2_retrieval_delta") or 0) == 0
                and meta.get("failed_reason") == ""
            )
            normal_pass += int(ok)
            base = baseline_by_id.get(case_id) or {}
            checks.append(
                {
                    "case": case_id,
                    "kind": "normal",
                    "check": "normal_no_gap_not_triggered",
                    "pass": bool(ok)
                    and base.get("contexts_unchanged") is True
                    and (base.get("semantic_reuse_meta") or {}).get("embedding_calls") == 0,
                    "details": {
                        "meta": meta,
                        "contexts_unchanged": row.get("contexts_unchanged"),
                        "normal_context_nonempty": row.get("normal_context_nonempty"),
                    },
                }
            )

    checks.append(
        {
            "check": "alias_2_of_2",
            "pass": alias_pass == 2 and alias_total == 2 and baseline_alias_rescued == 0,
            "details": {"alias_pass": alias_pass, "alias_total": alias_total, "baseline_rescued": baseline_alias_rescued},
        }
    )
    checks.append(
        {
            "check": "negative_0_of_2_false_recovery",
            "pass": neg_false_recoveries == 0 and neg_total == 2,
            "details": {"false_recoveries": neg_false_recoveries, "total": neg_total},
        }
    )
    checks.append(
        {
            "check": "normal_2_of_2_unchanged",
            "pass": normal_pass == 2 and normal_total == 2,
            "details": {"normal_pass": normal_pass, "normal_total": normal_total},
        }
    )
    checks.append(
        {
            "check": "embedding_budget_only_gap_cases",
            "pass": embedding_calls_formal == 4,
            "details": {
                "formal_embedding_calls": embedding_calls_formal,
                "baseline_embedding_calls": sum(
                    int(((row.get("semantic_reuse_meta") or {}).get("embedding_calls") or 0))
                    for row in baseline["cases"]
                ),
                "expected_gap_cases": 4,
            },
        }
    )

    failed = [row for row in checks if not row.get("pass")]
    result = {
        "total": len(checks),
        "passed": len(checks) - len(failed),
        "failed": failed,
        "all_pass": not failed,
        "checks": checks,
    }
    (HERE / "verify_result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({"total": result["total"], "passed": result["passed"], "all_pass": result["all_pass"], "failed": failed}, ensure_ascii=False, indent=1))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
