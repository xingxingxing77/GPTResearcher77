# -*- coding: utf-8 -*-
"""Evidence 121: stage 3 (21 fixed fixtures) under the plan 80 section 11.4 revision.

Changes versus the frozen fixtures are sample-definition only:
  NO01 expected answered + confirmation (was missing + no confirmation).
The group-level rule "non-uncertain fixtures must not show a confirmation" is
replaced by per-sample `expected_confirmation_required` checks.

Usage: python run_121.py [--call]
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
os.chdir(ROOT)
PROBE_DIR = ROOT / "outputs" / "plan80" / "item48"
E118 = ROOT / "outputs" / "plan80" / "evidence_118"
sys.path.insert(0, str(E118))
sys.path.insert(0, str(PROBE_DIR))

import acceptance_common as common  # noqa: E402
import run_pf  # noqa: E402

common.OUT = OUT
common.STAGE_CAP_USD = 1.50
probe = common.probe
writer_mod = probe.writer_mod


def now() -> str:
    return common.now()


def write_json(path: Path, payload: Any) -> None:
    common.write_json(path, payload)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sample_check(case: dict, status: str, meta: dict, declaration: dict) -> dict:
    """Per-sample judge: same checks as the probe, group rule replaced."""
    reasons: list[str] = []
    if status != case["expected_status"]:
        reasons.append(f"status={status}, expected={case['expected_status']}")
    slot_error = str((meta.get("slot_errors") or [""])[0] or "")
    if slot_error:
        reasons.append(f"slot_error={slot_error}")

    slots = list(meta.get("slots") or [[]])[0]
    visible_texts = [entry["text"] for entry in declaration["entries"]]
    combined_visible = "\n".join(
        [
            declaration["coverage_text"],
            *visible_texts,
            *(str(slot.get("slot") or "") for slot in slots),
        ]
    )
    for token in case.get("required_visible_tokens") or []:
        if token not in combined_visible:
            reasons.append(f"required token not visible: {token}")

    has_confirmation = "## 需要确认的信息" in declaration["coverage_text"]
    if "expected_confirmation_required" in case:
        expected = bool(case["expected_confirmation_required"])
        actual = any(slot.get("confirmation_required") is True for slot in slots)
        if actual != expected:
            reasons.append(
                f"confirmation_required={actual}, expected={expected}"
            )
        if expected:
            quote = next(
                (
                    str(slot.get("confirmation_quote") or "")
                    for slot in slots
                    if slot.get("confirmation_required") is True
                ),
                "",
            )
            if not quote or quote not in case["report_body"]:
                reasons.append("confirmation quote is not literal in report")
            if not has_confirmation:
                reasons.append("expected confirmation is not visible")
        elif has_confirmation:
            reasons.append("unexpected confirmation declaration")

    return {
        "pass": not reasons,
        "reasons": reasons,
        "status": status,
        "slot_error": slot_error,
        "slots": slots,
        "declaration": declaration,
    }


probe._sample_check = sample_check
run_pf._sample_check = sample_check


def build_cases() -> list[dict[str, Any]]:
    cases = []
    for case in probe._stage3_cases():
        row = dict(case)
        if row["sample_id"] == "NO01":
            row["revision"] = "plan 80 section 11.4 (sample-definition only)"
            row["expected_status_before_revision"] = row["expected_status"]
            row["expected_confirmation_required_before_revision"] = row[
                "expected_confirmation_required"
            ]
            row["expected_status"] = "answered"
            row["expected_confirmation_required"] = True
        cases.append(row)
    ids = [row["sample_id"] for row in cases]
    if len(ids) != 21 or len(set(ids)) != 21:
        raise SystemExit(f"stage 3 must be 21 unique fixtures, got {len(ids)}")
    return cases


def manifest() -> dict[str, Any]:
    files = []
    for path in sorted(OUT.rglob("*")):
        if not path.is_file():
            continue
        if "__pycache__" in path.parts or path.name == "MANIFEST.json":
            continue
        files.append(
            {
                "path": common.relative(path),
                "bytes": path.stat().st_size,
                "sha256": sha256(path),
            }
        )
    return {"generated_utc": now(), "file_count": len(files), "files": files}


async def run(with_calls: bool) -> int:
    cases = build_cases()
    fixture_source = ROOT / "outputs" / "wm_eval_partial_v5" / "frozen" / "direct_fixtures.json"
    freeze = {
        "generated_utc": now(),
        "fixture_source": common.relative(fixture_source),
        "fixture_source_sha256": sha256(fixture_source),
        "revisions": [
            {
                "sample_id": "NO01",
                "expected_status": {"before": "missing", "after": "answered"},
                "expected_confirmation_required": {"before": False, "after": True},
                "reason": "the two 是否-style slots read 'not disclosed' (answered + "
                "confirmation under rule 5); the third slot is ordinary and stays "
                "unanswered; the frozen volume's 'missing' expectation predates the "
                "rule-5 revision",
            }
        ],
        "group_rule": "per-sample expected_confirmation_required replaces the "
        "'non-uncertain group must not confirm' clause",
        "frozen_volume_modified": False,
        "product_code_modified": False,
        "cases": [
            {
                "sample_id": row["sample_id"],
                "fixture_group": row.get("fixture_group"),
                "expected_status": row["expected_status"],
                "expected_confirmation_required": row["expected_confirmation_required"],
                "facet_sha256": hashlib.sha256(row["facet_text"].encode("utf-8")).hexdigest(),
                "body_sha256": hashlib.sha256(row["report_body"].encode("utf-8")).hexdigest(),
            }
            for row in cases
        ],
    }
    write_json(OUT / "freeze_121.json", freeze)
    if not with_calls:
        print(json.dumps({"cases": len(cases), "with_calls": False}, ensure_ascii=False))
        write_json(OUT / "MANIFEST.json", manifest())
        return 0

    from dotenv import dotenv_values

    import httpx
    from openai import AsyncOpenAI

    env = dotenv_values(ROOT / ".env")
    client = AsyncOpenAI(
        base_url=env["OPENCODE_BASE_URL"].rstrip("/"),
        api_key=env["OPENCODE_API_KEY"],
        http_client=httpx.AsyncClient(trust_env=False, timeout=420),
        default_headers={"x-opencode-session": "gpt-researcher-plan80-evidence121-stage3"},
    )
    rows: list[dict[str, Any]] = []
    spent = 0.0
    stop_reason = "all 21 fixtures passed"
    try:
        for index, case in enumerate(cases, start=1):
            row = await run_pf._run_case(
                case, client, call_index=index, prior_cost=spent
            )
            rows.append(row)
            write_json(OUT / "stage3" / "fixtures21.json", rows)
            spent = round(
                spent
                + sum(
                    float(call["estimated_cost_usd"])
                    for call in row.get("calls", [])
                    if isinstance(call.get("estimated_cost_usd"), (int, float))
                ),
                8,
            )
            if not row.get("pass"):
                stop_reason = (
                    f"hard failure at {case['sample_id']}: "
                    + "; ".join(row.get("reasons") or [])
                )
                break
    finally:
        await client.close()

    ran = len(rows)
    facet_unknown = sum(1 for row in rows if row.get("check", {}).get("status") == "unknown")
    slot_error_rows = sum(
        1 for row in rows if str(row.get("check", {}).get("slot_error") or "")
    )
    empty_or_error_calls = sum(
        1
        for row in rows
        for call in row.get("calls", [])
        if call.get("empty_response")
        or call.get("request_error")
        or call.get("response_extraction_errors")
    )
    passed = sum(1 for row in rows if row.get("pass"))
    unknown_rate = round(facet_unknown / ran, 4) if ran else 0.0
    slot_error_rate = round(slot_error_rows / ran, 4) if ran else 0.0
    summary = {
        "generated_utc": now(),
        "outcome": "passed" if passed == 21 and ran == 21 else "stopped",
        "ran_count": ran,
        "pass_count": passed,
        "stop_reason": stop_reason,
        "facet_unknown_count": facet_unknown,
        "facet_unknown_rate": unknown_rate,
        "slot_error_rows": slot_error_rows,
        "slot_error_rate": slot_error_rate,
        "empty_or_error_calls": empty_or_error_calls,
        "new_model_calls": sum(len(row.get("calls", [])) for row in rows),
        "new_estimated_cost_usd": round(spent, 8),
        "cost_cap_usd": common.STAGE_CAP_USD,
        "product_commit": common.PRODUCT_COMMIT,
        "head": common.git_text("rev-parse", "HEAD"),
        "product_tests_diff_after": common.product_tests_diff() or "empty",
        "product_tests_status_after": common.product_tests_status() or "empty",
        "rows": [
            {
                "sample_id": row["sample_id"],
                "pass": row.get("pass"),
                "status": row.get("check", {}).get("status"),
                "reasons": row.get("reasons"),
                "calls": [
                    {
                        "request_model": call.get("request_model"),
                        "model_returned": call.get("model_returned"),
                        "reasoning_effort": call.get("reasoning_effort_requested"),
                        "empty_response": call.get("empty_response"),
                        "request_error": call.get("request_error"),
                        "estimated_cost_usd": call.get("estimated_cost_usd"),
                    }
                    for call in row.get("calls", [])
                ],
            }
            for row in rows
        ],
        "not_run": ["stage 4 main workflow", "second pass", "mapping", "blind review", "RAG"],
        "pushed": False,
    }
    write_json(OUT / "final_summary.json", summary)
    write_json(OUT / "MANIFEST.json", manifest())
    print(json.dumps(summary, ensure_ascii=False, indent=2)[:3000])
    return 0 if summary["outcome"] == "passed" else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--call", action="store_true")
    args = parser.parse_args()
    return asyncio.run(run(args.call))


if __name__ == "__main__":
    raise SystemExit(main())
