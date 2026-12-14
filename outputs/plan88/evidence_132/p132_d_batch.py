# -*- coding: utf-8 -*-
"""plan/88 批跑脚本（沿用 plan/86 工装）：把一份存档考卷的每个任务整条流程各跑一遍。

做法沿用报告 120 的 p150_f_batch_p80.py，改了四处：
  1. 考卷、工作目录做成参数（--exam v5 或 v6）；
  2. 补跑按计划 81 第 4.3 节：报错、空报告、拆小问走了备用做法的任务，各自动补跑一次，
     第一次的结果挪到旁边留底（目录名和守卫文件名加 _attempt1），两次结果都记；
  3. 中断后重跑会跳过已经有结果的任务，不重复花钱；
  4. 累计花费（之前的花费 + 这一批的花费）到 --global-cap 就不再开新任务。
资料袋服务要先单独起好（p125_f_dossier_server.py），这个脚本只检查它是否就绪。

每个任务一行输出，只有题号、计数、来源和花费。汇总写在 <工作目录>/<输出目录>/batch.json。

用法：
    .venv/Scripts/python.exe p125_h_batch.py --exam v5 --prior-spend 0.33 [--parallel 2] [--global-cap 10] [--only PE03,PE10]
返回码：0 补跑后没有报错、空报告、备用做法，守卫也全过；1 否则。
"""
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
RUNNER = Path(__file__).resolve().parent / "p132_c_runner.py"
WORK = Path(__file__).resolve().parent / "work"

# plan/86：从仓库 .env 取模型接口配置（OPENCODE_*），不把密钥写进脚本。
from dotenv import load_dotenv
load_dotenv(ROOT / ".env")
SERVER = os.environ.get("PLAN81_SERVER") or "http://127.0.0.1:8767"
MODEL = "deepseek-v4.1-flash"
UNIT_TIMEOUT_SEC = 1800
EXAMS = {
    "v5": {
        "frozen": [ROOT / "outputs" / "wm_eval_partial_v5" / "frozen", ROOT / "outputs" / "wm_eval_partial_v4" / "frozen"],
        "tasks": [f"PE{i:02d}" for i in range(1, 13)],
    },
    "v5r2": {
        "frozen": [ROOT / "outputs" / "wm_eval_partial_v5r2" / "frozen"],
        "tasks": [f"PE{i:02d}" for i in range(1, 13)],
    },
    "v6": {
        "frozen": [ROOT / "outputs" / "wm_eval_split_v6" / "frozen"],
        "tasks": [f"PG{i:02d}" for i in range(1, 15)],
    },
}


def read_unit(work_root: Path, out_root: str, tag: str) -> dict | None:
    meta_path = work_root / out_root / tag / "meta.json"
    if not meta_path.is_file():
        return None
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    guard_path = work_root / f"runner_guard_{tag}.json"
    guard = json.loads(guard_path.read_text(encoding="utf-8")) if guard_path.exists() else {}
    state = meta.get("task_state") or {}
    facets = state.get("facets") or []
    return {
        "unit": tag,
        "error": meta.get("error", ""),
        "report_chars": meta.get("report_chars", 0),
        "wall_sec": meta.get("wall_sec"),
        "cost_usd": meta.get("cost_usd"),
        "plan_coverage_source": state.get("plan_coverage_source"),
        "plan_coverage_seconds": state.get("plan_coverage_seconds"),
        "dropped_facets": state.get("dropped_facets"),
        "supplement_count": state.get("supplement_count"),
        "backfill_reasons": state.get("backfill_reasons"),
        "facet_count": len(facets),
        "answer_coverage_source": state.get("answer_coverage_source"),
        "answer_coverage_error": state.get("answer_coverage_error"),
        "answer_coverage_seconds": state.get("answer_coverage_seconds"),
        "declaration_gate_source": state.get("declaration_gate_source"),
        "guard_all_requests_model": guard.get("all_requests_model"),
        "guard_all_requests_low": guard.get("all_requests_low"),
        "guard_effort_enforced": guard.get("effort_enforced"),
        "guard_all_models_match": guard.get("all_models_match"),
        "guard_provider_records": len(guard.get("provider_records") or []),
        "date": meta.get("date"),
    }


def faulty(row: dict | None) -> bool:
    """需要补跑的情形：没跑出来、报错、空报告、拆小问走了备用做法。"""
    if row is None:
        return True
    return bool(
        row["error"] or not row["report_chars"] or row["plan_coverage_source"] != "llm"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exam", choices=sorted(EXAMS), required=True)
    parser.add_argument("--parallel", type=int, default=2)
    parser.add_argument("--prior-spend", type=float, required=True, help="这一轮之前已经花掉的钱（美元）")
    parser.add_argument("--global-cap", type=float, default=10.0, help="这一轮的总花费上限（美元）")
    parser.add_argument("--only", default="", help="只跑这些题号，逗号分隔；默认这份考卷全部任务")
    parser.add_argument("--no-rerun", action="store_true", help="只跑第一遍，不自动补跑")
    parser.add_argument("--run-tag", default="", help="这一批的标签（如 glm），会加进输出目录和单元前缀，避免和别的模型混在一起")
    parser.add_argument("--model", default=os.environ.get("PLAN81_MODEL", MODEL), help="这一批用的模型")
    parser.add_argument("--reasoning-effort", default=os.environ.get("PLAN81_REASONING_EFFORT", ""), help="思考强度；为空就不向接口发送")
    args = parser.parse_args()

    exam = EXAMS[args.exam]
    run_tag = args.run_tag.strip()
    model = args.model.strip()
    effort = args.reasoning_effort.strip()
    out_root = f"p81_{args.exam}" + (f"_{run_tag}" if run_tag else "")
    prefix = f"P81{args.exam.upper()}" + (run_tag.upper() if run_tag else "")
    phase = f"81{args.exam}"
    tasks = [task.strip() for task in args.only.split(",") if task.strip()] or list(exam["tasks"])
    for task in tasks:
        if task not in exam["tasks"]:
            raise SystemExit(f"{task} 不在 {args.exam} 考卷里")

    if not model:
        raise SystemExit("模型名为空")
    if not (os.environ.get("PLAN81_LLM_BASE_URL") or os.environ.get("OPENCODE_BASE_URL")):
        raise SystemExit("没有可用的模型接口地址")
    health = httpx.get(SERVER + "/healthz", timeout=10, trust_env=False)
    health.raise_for_status()

    work_root = WORK
    out_dir = WORK / out_root
    out_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["NO_PROXY"] = "localhost,127.0.0.1,::1"
    for key in list(env):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            env.pop(key, None)
    env.update(
        {
            "WORKING_MEMORY_PLAN_COVERAGE": "true",
            "WORKING_MEMORY_ANSWER_COVERAGE": "true",
            "WORKING_MEMORY_DECLARATION_GATE": "false",
            "OPENCODE_MODEL": model,
            "REASONING_EFFORT": effort,
            "PLAN81_MODEL": model,
            "PLAN81_REASONING_EFFORT": effort,
            "PLAN81_WORK": str(work_root),
            "PLAN81_SERVER": SERVER,
            "PYTHONIOENCODING": "utf-8",
        }
    )
    if not effort:
        # 空字符串会让配置解析报错；不设这个变量就是不向接口发送思考强度。
        env.pop("REASONING_EFFORT", None)

    spent = [0.0]
    lock = threading.Lock()

    def launch(task: str, tag: str, log_name: str) -> tuple[int, str, float]:
        unit_env = dict(env)
        unit_env["PLAN81_TAG"] = tag
        cmd = [
            str(PY),
            str(RUNNER),
            "--task", task,
            "--scenario", "smoke",
            "--tag", tag,
            "--out-root", out_root,
            "--work-root", str(work_root),
            "--frozen", str(exam["frozen"][0]),
            "--phase", phase,
            "--working-memory",
            "--working-memory-retry",
        ]
        started = time.time()
        exit_code, run_error = 0, ""
        try:
            with (work_root / log_name).open("wb") as fh:
                proc = subprocess.run(cmd, cwd=str(ROOT), env=unit_env, stdout=fh, stderr=subprocess.STDOUT, timeout=UNIT_TIMEOUT_SEC)
            exit_code = proc.returncode
        except subprocess.TimeoutExpired:
            exit_code, run_error = -9, "TimeoutExpired"
        except Exception as exc:  # 记下故障，不中断整批
            exit_code, run_error = -1, f"{type(exc).__name__}: {exc}"
        return exit_code, run_error, round(time.time() - started, 1)

    def charge(row: dict | None) -> None:
        with lock:
            if row and row.get("cost_usd") is not None:
                spent[0] += float(row["cost_usd"])

    def budget_left() -> bool:
        with lock:
            return args.prior_spend + spent[0] < args.global_cap

    def first_pass(task: str) -> dict:
        tag = f"{prefix}_{task}_on"
        row = read_unit(work_root, out_root, tag)
        if row is not None and not faulty(row):
            charge(row)
            print(json.dumps({"task": task, "stage": "first", "status": "already_done", "cost_usd": row["cost_usd"]}, ensure_ascii=False), flush=True)
            return {"task": task, "tag": tag, "first": row}
        if not budget_left():
            print(json.dumps({"task": task, "stage": "first", "status": "skipped_cap"}, ensure_ascii=False), flush=True)
            return {"task": task, "tag": tag, "first": row, "skipped": "cap_reached"}
        exit_code, run_error, wall = launch(task, tag, f"log_{tag}.log")
        row = read_unit(work_root, out_root, tag)
        if row is None:
            row = {"unit": tag, "error": run_error or f"no meta (exit {exit_code})", "report_chars": 0, "cost_usd": None}
        elif exit_code != 0 and not row["error"]:
            row["error"] = run_error or f"exit {exit_code}"
        row["exit"] = exit_code
        row["batch_wall_sec"] = wall
        charge(row)
        print(
            json.dumps(
                {
                    "task": task,
                    "stage": "first",
                    "exit": exit_code,
                    "error": row["error"],
                    "report_chars": row["report_chars"],
                    "plan_source": row.get("plan_coverage_source"),
                    "facets": row.get("facet_count"),
                    "dropped": row.get("dropped_facets"),
                    "cost_usd": row["cost_usd"],
                    "spend": round(spent[0], 6),
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
        return {"task": task, "tag": tag, "first": row}

    def archive(task: str, tag: str) -> None:
        unit_dir = work_root / out_root / tag
        if unit_dir.is_dir():
            unit_dir.rename(work_root / out_root / f"{tag}_attempt1")
        for name in (f"runner_guard_{tag}.json", f"log_{tag}.log"):
            source = work_root / name
            if source.is_file():
                source.rename(work_root / name.replace(tag, f"{tag}_attempt1"))

    def rerun(record: dict) -> dict:
        task, tag, row = record["task"], record["tag"], record["first"]
        if args.no_rerun or not faulty(row) or record.get("skipped"):
            return record
        if (work_root / out_root / f"{tag}_attempt1").exists() or (work_root / f"runner_guard_{tag}_attempt1.json").exists():
            record["rerun"] = read_unit(work_root, out_root, tag)
            record["rerun_archived"] = True
            charge(record["rerun"])
            return record
        if not budget_left():
            record["skipped_rerun"] = "cap_reached"
            return record
        archive(task, tag)
        exit_code, run_error, wall = launch(task, tag, f"log_{tag}.log")
        new_row = read_unit(work_root, out_root, tag)
        if new_row is None:
            new_row = {"unit": tag, "error": run_error or f"no meta (exit {exit_code})", "report_chars": 0, "cost_usd": None}
        elif exit_code != 0 and not new_row["error"]:
            new_row["error"] = run_error or f"exit {exit_code}"
        new_row["exit"] = exit_code
        new_row["batch_wall_sec"] = wall
        charge(new_row)
        record["rerun"] = new_row
        print(
            json.dumps(
                {
                    "task": task,
                    "stage": "rerun",
                    "exit": exit_code,
                    "error": new_row["error"],
                    "report_chars": new_row["report_chars"],
                    "plan_source": new_row.get("plan_coverage_source"),
                    "facets": new_row.get("facet_count"),
                    "dropped": new_row.get("dropped_facets"),
                    "cost_usd": new_row["cost_usd"],
                    "spend": round(spent[0], 6),
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
        return record

    with ThreadPoolExecutor(max_workers=max(1, args.parallel)) as pool:
        records = list(pool.map(first_pass, tasks))
    records = [rerun(record) for record in records]

    for record in records:
        record["final"] = record.get("rerun") or record["first"]
    final_rows = [record["final"] for record in records]
    still_faulty = [record["task"] for record in records if faulty(record["final"])]
    guard_failures = [
        record["task"]
        for record in records
        if not record["final"].get("guard_all_requests_model") or not record["final"].get("guard_all_models_match")
    ]
    payload = {
        "exam": args.exam,
        "out_root": out_root,
        "model": model,
        "reasoning_effort": effort or "not sent",
        "run_tag": run_tag,
        "identity_source": "provider response metadata (runner_guard_<标记>.json)",
        "product_commit": subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip(),
        "prior_spend": args.prior_spend,
        "global_cap": args.global_cap,
        "cost_usd": round(spent[0], 6),
        "cumulative_cost_usd": round(args.prior_spend + spent[0], 6),
        "tasks": tasks,
        "rerun_rule": "报错、空报告、拆小问走备用做法的任务各补跑一次；第一次的结果在 _attempt1 目录和文件里",
        "records": records,
        "summary": {
            "units": len(records),
            "rerun_tasks": sorted(record["task"] for record in records if record.get("rerun")),
            "faulty_after_rerun": still_faulty,
            "guard_failures": guard_failures,
            "cost_usd": round(spent[0], 6),
            "cumulative_cost_usd": round(args.prior_spend + spent[0], 6),
        },
    }
    (out_dir / "batch.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(payload["summary"], ensure_ascii=False, indent=1), flush=True)
    raise SystemExit(0 if not still_faulty and not guard_failures else 1)


if __name__ == "__main__":
    main()
