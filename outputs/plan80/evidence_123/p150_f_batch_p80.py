# -*- coding: utf-8 -*-
"""Run one 12-unit v5 end-to-end pass."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx


ROOT = Path(__file__).resolve().parents[3]
PY = ROOT / ".venv" / "Scripts" / "python.exe"
RUNNER = ROOT / "outputs" / "plan80" / "evidence_123" / "p150_e_runner_p80.py"
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5" / "frozen"
WORK = ROOT / "outputs" / "plan80" / "evidence_123" / "work"
SERVER = "http://127.0.0.1:8767"
MODEL = "deepseek-v4.1-flash"
TASKS = [f"PE{i:02d}" for i in range(1, 13)]
UNIT_TIMEOUT_SEC = 1800


def answer_fields(meta: dict) -> dict:
    state = meta.get("task_state") or {}
    return {
        "answer_coverage_source": state.get("answer_coverage_source"),
        "answer_coverage_error": state.get("answer_coverage_error"),
        "declaration_gate_source": state.get("declaration_gate_source"),
        "declaration_gate_error": state.get("declaration_gate_error"),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pass-no", type=int, choices=[1, 2], required=True)
    parser.add_argument("--parallel", type=int, default=2)
    parser.add_argument("--prior-spend", type=float, required=True)
    parser.add_argument("--global-cap", type=float, default=10.0)
    args = parser.parse_args()

    if (os.environ.get("OPENCODE_MODEL") or MODEL).strip() != MODEL:
        raise SystemExit("OPENCODE_MODEL mismatch")
    health = httpx.get(SERVER + "/healthz", timeout=10)
    health.raise_for_status()

    out_root = "p80a"
    prefix = "P80A"
    phase = "80a"
    units = [(task, f"{prefix}_{task}_on") for task in TASKS]
    env = dict(os.environ)
    env["NO_PROXY"] = "localhost,127.0.0.1,::1"
    for key in list(env):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            env.pop(key, None)
    env["WORKING_MEMORY_PLAN_COVERAGE"] = "true"
    env["WORKING_MEMORY_ANSWER_COVERAGE"] = "true"
    env["WORKING_MEMORY_DECLARATION_GATE"] = "false"
    env["OPENCODE_MODEL"] = MODEL
    env["REASONING_EFFORT"] = "low"

    spent = [0.0]
    lock = threading.Lock()

    def run_unit(unit: tuple[str, str]) -> dict:
        task, tag = unit
        with lock:
            over = args.prior_spend + spent[0] >= args.global_cap
        if over:
            return {
                "unit": tag,
                "task": task,
                "exit": -2,
                "error": "",
                "report_chars": 0,
                "cost_usd": None,
                "skipped": True,
                "skipped_reason": "global_budget_cap",
            }
        log_dir = WORK / out_root
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"log_{tag}.log"
        meta_path = log_dir / tag / "meta.json"
        cmd = [
            str(PY),
            str(RUNNER),
            "--task",
            task,
            "--scenario",
            "smoke",
            "--tag",
            tag,
            "--out-root",
            out_root,
            "--work-root",
            str(WORK),
            "--frozen",
            str(FROZEN),
            "--phase",
            phase,
            "--working-memory",
            "--working-memory-retry",
        ]
        unit_env = dict(env)
        unit_env["PLAN79_TAG"] = tag
        started = time.time()
        exit_code = 0
        run_error = ""
        try:
            with log_path.open("wb") as fh:
                proc = subprocess.run(
                    cmd,
                    cwd=str(ROOT),
                    env=unit_env,
                    stdout=fh,
                    stderr=subprocess.STDOUT,
                    timeout=UNIT_TIMEOUT_SEC,
                )
            exit_code = proc.returncode
        except subprocess.TimeoutExpired:
            exit_code = -9
            run_error = "TimeoutExpired"
        except Exception as exc:
            exit_code = -1
            run_error = f"{type(exc).__name__}: {exc}"
        wall = round(time.time() - started, 1)
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        guard_path = WORK / f"runner_guard_{tag}.json"
        guard = json.loads(guard_path.read_text(encoding="utf-8")) if guard_path.exists() else {}
        with lock:
            spent[0] += float(meta.get("cost_usd") or 0)
        row = {
            "unit": tag,
            "task": task,
            "exit": exit_code,
            "wall_sec": wall,
            "error": meta.get("error", "") or run_error,
            "report_chars": meta.get("report_chars", 0),
            "cost_usd": meta.get("cost_usd"),
            "plan_coverage_source": (meta.get("task_state") or {}).get("plan_coverage_source"),
            "plan_coverage_seconds": (meta.get("task_state") or {}).get("plan_coverage_seconds"),
            "answer_coverage_seconds": (meta.get("task_state") or {}).get("answer_coverage_seconds"),
            "guard_all_requests_low": guard.get("all_requests_low"),
            "guard_all_models_match": guard.get("all_models_match"),
            "guard_records": guard.get("provider_records", []),
            **answer_fields(meta),
        }
        print(json.dumps(row, ensure_ascii=False), flush=True)
        return row

    with ThreadPoolExecutor(max_workers=max(1, args.parallel)) as pool:
        rows = list(pool.map(run_unit, units))
    payload = {
        "pass": args.pass_no,
        "model": MODEL,
        "reasoning_effort": "low",
        "identity_source": "provider response metadata",
        "prior_spend": args.prior_spend,
        "global_cap": args.global_cap,
        "cost_usd": round(spent[0], 6),
        "cumulative_cost_usd": round(args.prior_spend + spent[0], 6),
        "rows": rows,
    }
    summary_path = WORK / out_root / f"batch_80a.json"
    summary_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    failures = [row for row in rows if row["exit"] != 0 or row["error"]]
    empties = [row for row in rows if not row.get("report_chars")]
    guard_failures = [
        row
        for row in rows
        if not row.get("guard_all_requests_low") or not row.get("guard_all_models_match")
    ]
    empty_or_error_calls = len(failures) + len(empties)
    print(
        json.dumps(
            {
                "pass": args.pass_no,
                "units": len(rows),
                "failures": len(failures),
                "empty_reports": len(empties),
                "guard_failures": len(guard_failures),
                "cost_usd": payload["cost_usd"],
                "cumulative_cost_usd": payload["cumulative_cost_usd"],
            },
            ensure_ascii=False,
            indent=1,
        )
    )
    if failures or empties or guard_failures or empty_or_error_calls > 2:
        raise SystemExit(2)
    if payload["cumulative_cost_usd"] > args.global_cap:
        raise SystemExit(3)


if __name__ == "__main__":
    main()
