# -*- coding: utf-8 -*-
"""Evidence 122: resume stage 3 after restoring NO01 to the frozen expectation.

- Rows 1-16 of evidence_121 are replayed from their stored responses (0 model calls).
- NO01 expectation is restored to the frozen value (missing, no confirmation): the
  frozen plan applies the existence exception when "the facet itself" asks whether,
  and NO01's facet also asks a non-existence question, so the product's whole-facet
  reading is compliant. The plan 80 section 11.4 revision is therefore withdrawn.
- NO01, NO02, NO03, NO04 are called once each.

Usage: python run_122.py [--call]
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
E118 = ROOT / "outputs" / "plan80" / "evidence_118"
E121 = ROOT / "outputs" / "plan80" / "evidence_121"
sys.path.insert(0, str(E118))
sys.path.insert(0, str(ROOT / "outputs" / "plan80" / "item48"))
sys.path.insert(0, str(E121))

import acceptance_common as common  # noqa: E402
import run_121  # noqa: E402
import run_pf  # noqa: E402

common.OUT = OUT
common.STAGE_CAP_USD = 1.50
probe = common.probe
# run_121 installed the per-sample judge on both modules at import time.
sample_check = run_121.sample_check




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


def build_cases() -> dict[str, dict[str, Any]]:
    return {case["sample_id"]: dict(case) for case in probe._stage3_cases()}


def stored_calls() -> dict[str, dict[str, Any]]:
    rows = {}
    for path in sorted((E121 / "calls").glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        rows[str(payload.get("sample_id"))] = {
            "path": path,
            "payload": payload,
        }
    return rows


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


async def replay_row(
    case: dict[str, Any], stored: dict[str, Any]
) -> dict[str, Any]:
    call = stored["payload"]
    raw = str(call.get("raw_response") or "")
    checks = {
        "request_model_matches": call.get("request_model") == common.MODEL,
        "actual_model_matches": call.get("model_returned") == common.MODEL,
        "reasoning_effort_low": call.get("reasoning_effort_requested") == common.EFFORT,
        "raw_response_nonempty": bool(raw.strip()),
        "source_call_sha256": sha256(stored["path"]),
    }
    identity_ok = all(
        checks[key]
        for key in (
            "request_model_matches",
            "actual_model_matches",
            "reasoning_effort_low",
            "raw_response_nonempty",
        )
    )
    if not identity_ok:
        return {
            "sample_id": case["sample_id"],
            "pass": False,
            "reasons": ["stored response failed identity checks"],
            "calls": [call],
            "checks": checks,
        }

    async def stored_llm_call(_prompt: str) -> str:
        return raw

    statuses, meta = await probe.check_answer_coverage_llm(
        case["query"], [case["facet_text"]], case["report_body"], stored_llm_call
    )
    if statuses is None:
        return {
            "sample_id": case["sample_id"],
            "pass": False,
            "reasons": [f"reparse fallback: {meta.get('error')}"],
            "calls": [call],
            "checks": checks,
        }
    declaration = probe._build_declaration(case["facet_text"], statuses[0], meta)
    check = sample_check(case, statuses[0], meta, declaration)
    return {
        "sample_id": case["sample_id"],
        "pass": bool(check["pass"]),
        "reasons": check.get("reasons") or [],
        "status": statuses[0],
        "check": check,
        "calls": [call],
        "checks": checks,
        "replayed_from_stored_response": True,
        "additional_model_calls": 0,
    }


async def run(with_calls: bool) -> int:
    cases = build_cases()
    stored = stored_calls()
    if len(cases) != 21:
        raise SystemExit(f"expected 21 fixtures, got {len(cases)}")
    if len(stored) < 16:
        raise SystemExit(f"expected at least 16 stored responses, got {len(stored)}")

    before = {pid: sha256(info["path"]) for pid, info in stored.items()}
    rows: list[dict[str, Any]] = []
    order = [case["sample_id"] for case in probe._stage3_cases()]
    for sample_id in order:
        if sample_id not in stored:
            break
        row = await replay_row(cases[sample_id], stored[sample_id])
        rows.append(row)
        if not row.get("pass"):
            break
    after = {
        pid: sha256(info["path"]) for pid, info in stored_calls().items()
    }
    evidence_readonly = before == after

    freeze = {
        "generated_utc": now(),
        "replayed_from": common.relative(E121),
        "replayed_count": len(rows),
        "evidence_readonly_match": evidence_readonly,
        "revision_withdrawn": {
            "sample_id": "NO01",
            "expected_status": {"restored": "missing", "withdrawn": "answered"},
            "expected_confirmation_required": {"restored": False, "withdrawn": True},
            "reason": "the frozen plan applies the existence exception when the facet "
            "itself asks whether/how; NO01's facet also asks a non-existence question, "
            "so the product's whole-facet absence reading is compliant. The pre-run "
            "slot-level revision was withdrawn after one call.",
            "model_call_evidence": "outputs/plan80/evidence_121/calls/0017_NO01.json",
            "no_new_call": "the NO01 input (facet + body) is unchanged; its stored response is re-judged under the restored expectation",
        },
        "frozen_volume_modified": False,
        "product_code_modified": False,
    }
    write_json(OUT / "freeze_122.json", freeze)

    if not with_calls:
        print(json.dumps({"cases": len(cases), "replayed": len(rows), "with_calls": False}, ensure_ascii=False))
        return 0

    from dotenv import dotenv_values

    import httpx
    from openai import AsyncOpenAI

    env = dotenv_values(ROOT / ".env")
    client = AsyncOpenAI(
        base_url=env["OPENCODE_BASE_URL"].rstrip("/"),
        api_key=env["OPENCODE_API_KEY"],
        http_client=httpx.AsyncClient(trust_env=False, timeout=420),
        default_headers={"x-opencode-session": "gpt-researcher-plan80-evidence122-stage3"},
    )
    prior = json.loads((E121 / "final_summary.json").read_text(encoding="utf-8"))
    spent = float(prior.get("new_estimated_cost_usd") or 0.0)
    stop_reason = "all 21 fixtures passed"
    done = {row["sample_id"] for row in rows}
    try:
        for sample_id in order:
            if sample_id in done:
                continue
            existing = sorted((OUT / "calls").glob(f"*_{sample_id}.json"))
            if existing:
                row = await replay_row(
                    cases[sample_id],
                    {"path": existing[0], "payload": json.loads(existing[0].read_text(encoding="utf-8"))},
                )
                rows.append(row)
            else:
                row = await run_pf._run_case(
                    cases[sample_id], client, call_index=len(rows) + 1, prior_cost=spent
                )
                rows.append(row)
                spent = round(
                    spent
                    + sum(
                        float(call["estimated_cost_usd"])
                        for call in row.get("calls", [])
                        if isinstance(call.get("estimated_cost_usd"), (int, float))
                    ),
                    8,
                )
            write_json(OUT / "stage3" / "fixtures21_resume.json", rows)
            if not row.get("pass"):
                stop_reason = (
                    f"hard failure at {sample_id}: "
                    + "; ".join(row.get("reasons") or [])
                )
                break
    finally:
        await client.close()

    ran = len(rows)
    passed = sum(1 for row in rows if row.get("pass"))
    facet_unknown = sum(1 for row in rows if row.get("check", {}).get("status") == "unknown")
    slot_error_rows = sum(1 for row in rows if str(row.get("check", {}).get("slot_error") or ""))
    errors = sum(
        1
        for row in rows
        for call in row.get("calls", [])
        if call.get("empty_response") or call.get("request_error") or call.get("response_extraction_errors")
    )
    summary = {
        "generated_utc": now(),
        "outcome": "passed" if passed == 21 and ran == 21 else "stopped",
        "ran_count": ran,
        "pass_count": passed,
        "stop_reason": stop_reason,
        "facet_unknown_rate": round(facet_unknown / ran, 4) if ran else 0.0,
        "slot_error_rate": round(slot_error_rows / ran, 4) if ran else 0.0,
        "empty_or_error_calls": errors,
        "new_model_calls": sum(len(row.get("calls", [])) for row in rows if not row.get("replayed_from_stored_response")),
        "new_estimated_cost_usd": round(spent, 8),
        "cost_cap_usd": common.STAGE_CAP_USD,
        "evidence_121_readonly": evidence_readonly,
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
                "replayed": bool(row.get("replayed_from_stored_response")),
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
