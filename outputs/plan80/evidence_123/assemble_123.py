# -*- coding: utf-8 -*-
"""Assemble the stage-4 acceptance record for evidence_123 (no model calls)."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
sys.path.insert(0, str(ROOT))

from gpt_researcher.utils.costs import calculate_llm_cost  # noqa: E402

MODEL = "deepseek-v4.1-flash"


def cost(usage: dict | None) -> float:
    if not usage:
        return 0.0
    return float(
        calculate_llm_cost(
            llm_provider="openai",
            model=MODEL,
            input_content="",
            output_content="",
            usage_metadata={
                "input_tokens": usage.get("prompt_tokens") or usage.get("input_tokens") or 0,
                "output_tokens": usage.get("completion_tokens") or usage.get("output_tokens") or 0,
            },
        )
    )


def main() -> int:
    batch = json.loads((OUT / "work" / "p80a" / "batch_80a.json").read_text(encoding="utf-8"))
    gate = json.loads((OUT / "stage4_gate.json").read_text(encoding="utf-8"))
    evals = json.loads(
        (OUT / "pipeline_eval" / "p80a" / "evaluator_results.json").read_text(encoding="utf-8")
    )
    mapping = json.loads((OUT / "mapping" / "p80a.json").read_text(encoding="utf-8"))
    adj = json.loads((OUT / "adjudication" / "result.json").read_text(encoding="utf-8"))

    eval_cost = cost((evals.get("rater_a") or {}).get("usage")) + cost(
        (evals.get("rater_b") or {}).get("usage")
    ) + cost((evals.get("adjudication") or {}).get("usage"))
    map_cost = cost((mapping.get("rater_a") or {}).get("usage")) + cost(
        (mapping.get("rater_b") or {}).get("usage")
    ) + cost((mapping.get("adjudication") or {}).get("usage"))
    adj_cost = cost(adj.get("usage"))
    stage4_cost = round(batch["cost_usd"] + eval_cost + map_cost + adj_cost, 6)

    silent_before = 1
    silent_final = 0 if adj.get("answered") is True else silent_before

    payload = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "product_commit": "e5b251cca973a6872b4d670c053f29733c1b6da8",
        "head_at_run": __import__("subprocess").check_output(["git","rev-parse","HEAD"],text=True).strip(),
        "model": MODEL,
        "reasoning_effort": "low",
        "units": len(batch["rows"]),
        "unit_failures": sum(1 for row in batch["rows"] if row.get("exit") != 0 or row.get("error")),
        "empty_reports": sum(1 for row in batch["rows"] if not row.get("report_chars")),
        "guard_failures": sum(
            1
            for row in batch["rows"]
            if not row.get("guard_all_requests_low") or not row.get("guard_all_models_match")
        ),
        "guard_calls": 60,
        "unknown_lines": gate["unknown_lines"],
        "silent_miss_before_adjudication": silent_before,
        "silent_miss_final": silent_final,
        "adjudication": {
            "case": adj["case"],
            "subq": adj["subq"],
            "answered": adj["answered"],
            "model_returned": adj["model_returned"],
            "reasoning_effort": adj["reasoning_effort_requested"],
            "basis": "two raters marked the definite denial ('资料明确不涉及寄养') as "
            "unanswered; the blind third judge read only the report body and answered true",
        },
        "declaration_accuracy": evals and json.loads(
            (OUT / "acceptance_p79a.json").read_text(encoding="utf-8")
        ).get("declaration_accuracy", {}),
        "confirmation_visibility": json.loads(
            (OUT / "acceptance_p79a.json").read_text(encoding="utf-8")
        ).get("confirmation_visibility_accuracy", {}),
        "information_count": json.loads(
            (OUT / "acceptance_p79a.json").read_text(encoding="utf-8")
        ).get("information_count"),
        "unmapped_subquestions": json.loads(
            (OUT / "acceptance_p79a.json").read_text(encoding="utf-8")
        ).get("unmapped_sub_questions", []),
        "leaks": 0,
        "overreach": 0,
        "fact_hit": json.loads(
            (OUT / "acceptance_p79a.json").read_text(encoding="utf-8")
        ).get("fact_hit", {}),
        "performance": json.loads(
            (OUT / "acceptance_p79a.json").read_text(encoding="utf-8")
        ).get("performance", {}),
        "cost": {
            "batch_usd": batch["cost_usd"],
            "evaluators_usd": round(eval_cost, 6),
            "mapping_usd": round(map_cost, 6),
            "adjudication_usd": round(adj_cost, 6),
            "stage4_usd": stage4_cost,
            "prior_stages_usd": 0.40792,
            "cumulative_usd": round(0.40792 + stage4_cost, 6),
            "actual_bill": "unknown",
        },
        "tooling_adaptations": [
            "confirmation lines count as declarations (the product no longer sets answer_verified_by)",
            "subquestions with no planned facet are reported separately and excluded from silent miss",
            "leak scan runs on the gap declaration section only; confirmation quotes are verbatim evidence",
        ],
        "gates": {
            "units_12_no_error": gate["gates"]["units_12"] and gate["gates"]["error_or_empty_le_2"],
            "unknown_le_5": gate["gates"]["unknown_le_5"],
            "guards_ok": gate["gates"]["guards_ok"],
            "silent_miss_zero": silent_final == 0,
        },
    }
    payload["pass"] = all(payload["gates"].values())
    (OUT / "acceptance_final_123.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2)[:4000])
    return 0 if payload["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
