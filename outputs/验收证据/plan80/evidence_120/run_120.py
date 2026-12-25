# -*- coding: utf-8 -*-
"""Evidence 120 runner: replay six stored responses, re-judge PF01, then (optionally)
call the model for PF03 and PF04 only.

Usage:
  python run_120.py               # zero-model part only (reuse + PF01 re-judge)
  python run_120.py --call        # after approval: also run PF03 and PF04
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
# The probe reads legacy friend modules that use repo-relative paths.
os.chdir(ROOT)
PROBE_DIR = ROOT / "outputs" / "plan80" / "item48"
E118 = ROOT / "outputs" / "plan80" / "evidence_118"
SAMPLES_PATH = OUT / "sample_definitions_120.json"
NEW_IDS = ["PF03", "PF04"]

sys.path.insert(0, str(E118))
sys.path.insert(0, str(PROBE_DIR))

import acceptance_common as common  # noqa: E402
import run_pf  # noqa: E402
import reuse6  # noqa: E402

common.OUT = OUT
reuse6.OUT = OUT
probe = common.probe
probe._sample_check = run_pf._sample_check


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


def load_samples() -> dict[str, dict[str, Any]]:
    payload = json.loads(SAMPLES_PATH.read_text(encoding="utf-8"))
    return {row["sample_id"]: row for row in payload["samples"]}


def test_record() -> dict[str, Any]:
    output = (OUT / "pytest_11_files.output.txt").read_text(encoding="utf-8")
    exit_code = int(
        (OUT / "pytest_11_files.exit_code.txt")
        .read_text(encoding="utf-8")
        .strip()
        .split("=", 1)[1]
    )
    node_line = next(
        (line for line in reversed(output.splitlines()) if "passed" in line),
        "",
    )
    full_output = (OUT / "pytest_full_memory.output.txt")
    full_exit = None
    full_line = ""
    if full_output.is_file():
        full_text = full_output.read_text(encoding="utf-8")
        full_exit = int(
            (OUT / "pytest_full_memory.exit_code.txt")
            .read_text(encoding="utf-8")
            .strip()
            .split("=", 1)[1]
        )
        full_line = next(
            (line for line in reversed(full_text.splitlines()) if "passed" in line),
            "",
        )
    return {
        "fixed_11_exit_code": exit_code,
        "fixed_11_summary_line": node_line.strip(),
        "full_memory_exit_code": full_exit,
        "full_memory_summary_line": full_line.strip(),
        "product_commit": common.PRODUCT_COMMIT,
        "product_commit_scope": common.product_tests_diff() or "empty",
    }


async def rejudge_pf01(samples: dict[str, dict[str, Any]]) -> dict[str, Any]:
    case = dict(samples["PF01"])
    call_path = E118 / "calls" / "0001_PF01.json"
    call = json.loads(call_path.read_text(encoding="utf-8"))
    raw = str(call.get("raw_response") or "")
    checks = {
        "source_call_exists": call_path.is_file(),
        "sample_id_matches": call.get("sample_id") == "PF01",
        "request_model_matches": call.get("request_model") == common.MODEL,
        "actual_model_matches": call.get("model_returned") == common.MODEL,
        "reasoning_effort_low": call.get("reasoning_effort_requested") == common.EFFORT,
        "raw_response_nonempty": bool(raw.strip()),
    }
    if not all(checks.values()):
        return {
            "generated_utc": now(),
            "pass": False,
            "checks": checks,
            "model_calls": 0,
            "reasons": ["stored PF01 response failed identity checks"],
        }

    async def stored_llm_call(_prompt: str) -> str:
        return raw

    statuses, meta = await probe.check_answer_coverage_llm(
        case["query"], [case["facet_text"]], case["report_body"], stored_llm_call
    )
    if statuses is None:
        return {
            "generated_utc": now(),
            "pass": False,
            "checks": checks,
            "model_calls": 0,
            "reasons": [f"reparse fallback: {meta.get('error')}"],
        }
    declaration = probe._build_declaration(case["facet_text"], statuses[0], meta)
    check = run_pf._sample_check(case, statuses[0], meta, declaration)
    return {
        "generated_utc": now(),
        "pass": bool(check["pass"]),
        "sample_id": "PF01",
        "checks": checks,
        "model_calls": 0,
        "status": statuses[0],
        "meta": meta,
        "declaration": declaration,
        "check": check,
        "reasons": check.get("reasons") or [],
        "judge_fix": "forbid_gap_declarations=False baked into samples_120; no model call",
    }


async def call_two(samples: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], str, float]:
    from dotenv import dotenv_values

    import httpx
    from openai import AsyncOpenAI

    env = dotenv_values(ROOT / ".env")
    client = AsyncOpenAI(
        base_url=env["OPENCODE_BASE_URL"].rstrip("/"),
        api_key=env["OPENCODE_API_KEY"],
        http_client=httpx.AsyncClient(trust_env=False, timeout=420),
        default_headers={"x-opencode-session": "gpt-researcher-plan80-evidence120-pf"},
    )
    rows: list[dict[str, Any]] = []
    spent = 0.0
    stop_reason = "PF03 and PF04 passed"
    try:
        for index, sample_id in enumerate(NEW_IDS, start=1):
            row = await run_pf._run_case(
                samples[sample_id], client, call_index=index, prior_cost=spent
            )
            rows.append(row)
            write_json(OUT / "new_call_rows.json", rows)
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
                    f"hard failure at {sample_id}: " + "; ".join(row.get("reasons") or [])
                )
                break
    finally:
        await client.close()
    return rows, stop_reason, spent


async def replay_stored(samples: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Re-judge the already persisted PF03/PF04 calls without any model call."""
    rows: list[dict[str, Any]] = []
    for index, sample_id in enumerate(NEW_IDS, start=1):
        path = OUT / "calls" / f"{index:04d}_{sample_id}.json"
        call = json.loads(path.read_text(encoding="utf-8"))
        raw = str(call.get("raw_response") or "")
        checks = {
            "stored_call_exists": path.is_file(),
            "sample_id_matches": call.get("sample_id") == sample_id,
            "request_model_matches": call.get("request_model") == common.MODEL,
            "actual_model_matches": call.get("model_returned") == common.MODEL,
            "reasoning_effort_low": call.get("reasoning_effort_requested") == common.EFFORT,
            "raw_response_nonempty": bool(raw.strip()),
        }
        if not all(checks.values()):
            rows.append(
                {
                    "sample_id": sample_id,
                    "pass": False,
                    "reasons": ["stored response failed identity checks"],
                    "calls": [call],
                    "identity_checks": checks,
                }
            )
            continue
        case = samples[sample_id]

        async def stored_llm_call(_prompt: str, raw_text: str = raw) -> str:
            return raw_text

        statuses, meta = await probe.check_answer_coverage_llm(
            case["query"], [case["facet_text"]], case["report_body"], stored_llm_call
        )
        if statuses is None:
            rows.append(
                {
                    "sample_id": sample_id,
                    "pass": False,
                    "reasons": [f"reparse fallback: {meta.get('error')}"],
                    "calls": [call],
                    "identity_checks": checks,
                }
            )
            continue
        declaration = probe._build_declaration(case["facet_text"], statuses[0], meta)
        check = run_pf._sample_check(case, statuses[0], meta, declaration)
        rows.append(
            {
                "sample_id": sample_id,
                "pass": bool(check["pass"]),
                "reasons": check.get("reasons") or [],
                "check": check,
                "calls": [call],
                "product_meta": meta,
                "identity_checks": checks,
                "replayed_from_stored_response": True,
                "additional_model_calls": 0,
            }
        )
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


async def run(with_calls: bool, judge_only: bool = False) -> int:
    samples = load_samples()
    freeze = json.loads((OUT / "freeze_120.json").read_text(encoding="utf-8"))
    tests = test_record()

    reuse = await reuse6._run()
    write_json(OUT / "reuse" / "summary.json", reuse)

    pf01 = await rejudge_pf01(samples)
    write_json(OUT / "pf01_rejudge.json", pf01)
    pf01_row = {
        "sample_id": "PF01",
        "pass": pf01["pass"],
        "reasons": pf01["reasons"],
        "check": pf01.get("check"),
        "calls": [],
        "product_meta": pf01.get("meta"),
        "rejudged_from_stored_response": True,
        "additional_model_calls": 0,
    }
    stop_reason = "zero-model part complete"
    spent = 0.0

    preflight = {
        "generated_utc": now(),
        "reuse_all_six_pass": reuse["all_six_pass"],
        "pf01_pass": pf01["pass"],
        "fixed_11_passed": tests["fixed_11_exit_code"] == 0,
        "full_memory_passed": tests["full_memory_exit_code"] == 0,
        "product_tests_clean": not common.product_tests_diff()
        and not common.product_tests_status(),
        "model_config": common.model_config(),
        "samples_path": common.relative(SAMPLES_PATH),
        "samples_sha256": sha256(SAMPLES_PATH),
        "freeze": freeze,
        "with_calls": with_calls,
        "judge_only": judge_only,
    }
    preflight["ready_for_new_calls"] = all(
        [
            preflight["reuse_all_six_pass"],
            preflight["pf01_pass"],
            preflight["fixed_11_passed"],
            preflight["full_memory_passed"],
            preflight["product_tests_clean"],
            preflight["model_config"]["ready"],
        ]
    )
    write_json(OUT / "preflight.json", preflight)

    replayed_cost = 0.0
    if judge_only:
        new_rows = await replay_stored(samples)
        replayed_cost = round(
            sum(
                float(call.get("estimated_cost_usd"))
                for row in new_rows
                for call in row.get("calls", [])
                if isinstance(call.get("estimated_cost_usd"), (int, float))
            ),
            8,
        )
        spent = replayed_cost
        stop_reason = (
            "stored PF03/PF04 responses re-judged after a summary-assembly bug "
            "(the first summary dropped the PF01 row); 0 new model calls"
        )
    elif with_calls:
        if not preflight["ready_for_new_calls"]:
            new_rows = []
            stop_reason = "preflight failed before new calls"
        else:
            new_rows, stop_reason, spent = await call_two(samples)
    else:
        new_rows = []
        stop_reason = "zero-model part only; PF03/PF04 not called"

    rows = [pf01_row] + [row for row in new_rows]
    reuse_ok = bool(reuse["all_six_pass"])
    new_ok = len(rows) == 3 and all(row.get("pass") for row in rows)
    calls = [call for row in rows for call in row.get("calls", [])]
    model_ok = all(
        call.get("request_model") == common.MODEL
        and call.get("model_returned") == common.MODEL
        and call.get("reasoning_effort_requested") == common.EFFORT
        for call in calls
    )
    no_errors = all(
        not call.get("empty_response")
        and not call.get("request_error")
        and not call.get("response_extraction_errors")
        for call in calls
    )
    summary = {
        "generated_utc": now(),
        "outcome": "passed" if (reuse_ok and new_ok and model_ok and no_errors) else "incomplete",
        "all_nine_pass": reuse_ok and new_ok and len(calls) == 2 and model_ok and no_errors,
        "stop_reason": stop_reason,
        "product_commit": common.PRODUCT_COMMIT,
        "head": common.git_text("rev-parse", "HEAD"),
        "dev": common.git_text("rev-parse", "dev"),
        "product_tests_diff_after": common.product_tests_diff() or "empty",
        "product_tests_status_after": common.product_tests_status() or "empty",
        "tests": tests,
        "reuse": {
            "all_six_pass": reuse["all_six_pass"],
            "pass_count": reuse["pass_count"],
            "model_calls": reuse["model_calls"],
            "rows": [
                {
                    "sample_id": row["sample_id"],
                    "pass": row["pass"],
                    "status": row.get("status"),
                    "reasons": row.get("reasons"),
                    "source_call_path": row.get("source_call_path"),
                    "estimated_cost_usd": row.get("estimated_cost_usd"),
                }
                for row in reuse["rows"]
            ],
        },
        "new_rows": [
            {
                "sample_id": row["sample_id"],
                "pass": row["pass"],
                "status": row.get("check", {}).get("status"),
                "reasons": row.get("reasons"),
                "calls": [
                    {
                        "request_model": call.get("request_model"),
                        "model_returned": call.get("model_returned"),
                        "reasoning_effort": call.get("reasoning_effort_requested"),
                        "usage": call.get("usage"),
                        "empty_response": call.get("empty_response"),
                        "request_error": call.get("request_error"),
                        "response_extraction_errors": call.get("response_extraction_errors"),
                        "estimated_cost_usd": call.get("estimated_cost_usd"),
                        "persisted_path": call.get("persisted_path"),
                    }
                    for call in row.get("calls", [])
                ],
                "check": row.get("check"),
            }
            for row in rows
        ],
        "ran_new_sample_ids": [row["sample_id"] for row in rows if row.get("calls")],
        "new_model_calls": len(calls),
        "new_request_model": common.MODEL,
        "new_reasoning_effort": common.EFFORT,
        "new_estimated_cost_usd": round(spent, 8),
        "replayed_stored_estimated_cost_usd": replayed_cost,
        "judge_only": judge_only,
        "actual_bill_usd": "unknown",
        "not_run": [
            "stage3 fixtures",
            "stage4 main workflow",
            "second pass",
            "mapping",
            "blind review",
            "RAG",
        ],
        "pushed": False,
        "preflight": {
            key: preflight[key]
            for key in ("ready_for_new_calls", "with_calls", "judge_only", "samples_sha256")
        },
    }
    write_json(OUT / "final_summary.json", summary)
    write_json(OUT / "MANIFEST.json", manifest())
    print(json.dumps(summary, ensure_ascii=False, indent=2)[:4000])
    return 0 if summary["all_nine_pass"] else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--call", action="store_true")
    parser.add_argument("--judge-only", action="store_true")
    args = parser.parse_args()
    if args.call and args.judge_only:
        raise SystemExit("choose either --call or --judge-only")
    return asyncio.run(run(args.call, args.judge_only))


if __name__ == "__main__":
    raise SystemExit(main())
