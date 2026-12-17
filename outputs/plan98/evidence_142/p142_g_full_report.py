# -*- coding: utf-8 -*-
"""plan/98 完整报告路径开/关改写对照（阶段二用，默认不运行）。

- 固定资料袋：p142_b_dossier_server.py（v5r2 冻结资料，端口 8791）
- 固定任务：task_selection.json 选出的 v5r2 冻结任务；子查询固定为该题冻结
  sub_questions（加原始 query），由验收工装替换 plan_research，避免规划波动；
  其余流程走产品完整报告路径（conduct_research + write_report）。
- 工装控制，不改产品默认：替换 plan_research 为固定子查询、并在开/关两种模式
  都设 WORKING_MEMORY_PLAN_COVERAGE=false，均只属于本轮验收工装（产品 default.py
  未改、默认仍开启计划覆盖）；开/关两种模式除 WORKING_MEMORY_LLM_REWRITE 外，
  所有环境变量、模型、接口地址、token 额度、资料袋、日期、提交与样本保持一致。
- 开/关改写各 2 遍，交替顺序，同模型、同日期、同配置；记录总墙钟、改写阶段耗时、
  调用次数、费用与原始改写请求/响应；总费用超过 10 美元时按预注册停止。

用法：
    .venv/Scripts/python.exe p142_g_full_report.py [--task PE04] [--runs 2]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5r2" / "frozen"
WORK = HERE / "work" / "full_report"
_DEFAULT_PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
PYTHON = str(_DEFAULT_PYTHON if _DEFAULT_PYTHON.is_file() else Path("E:/GPT Researcher/.venv/Scripts/python.exe"))
DOSSIER_PORT = 8791
COST_STOP_USD = 10.0


def wait_http(url: str, timeout_s: int) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            if httpx.get(url, timeout=3, trust_env=False).status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(1.0)
    return False


def load_env() -> dict[str, str]:
    values = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}
    env = os.environ.copy()
    for key in list(env):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            env.pop(key, None)
    env.update(values)
    env["NO_PROXY"] = "localhost,127.0.0.1,::1"
    return env


def build_run_env(base: dict[str, str], task_id: str, mode: str) -> dict[str, str]:
    model = (base.get("OPENCODE_MODEL") or "deepseek-v4.1-flash").strip()
    base_url = (base.get("OPENCODE_BASE_URL") or "").strip().rstrip("/")
    api_key = (base.get("OPENCODE_API_KEY") or "").strip()
    llm_kwargs = {
        "max_tokens": 65536,
        "default_headers": {
            "x-opencode-session": f"gpt-researcher-plan98-full-{mode}-{task_id}",
            "User-Agent": "gpt-researcher/plan98",
        },
    }
    env = dict(base)
    env.update(
        {
            "OPENAI_BASE_URL": base_url,
            "OPENAI_API_KEY": api_key,
            "FAST_LLM": f"openai:{model}",
            "SMART_LLM": f"openai:{model}",
            "STRATEGIC_LLM": f"openai:{model}",
            "FAST_TOKEN_LIMIT": "65536",
            "SMART_TOKEN_LIMIT": "65536",
            "STRATEGIC_TOKEN_LIMIT": "65536",
            "LLM_KWARGS": json.dumps(llm_kwargs, ensure_ascii=False),
            "EMBEDDING": "ollama:bge-m3",
            "OLLAMA_BASE_URL": base.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
            "RETRIEVER": "custom",
            "RETRIEVER_ENDPOINT": f"http://127.0.0.1:{DOSSIER_PORT}/search",
            "RETRIEVER_ARG_TASK": task_id,
            "MEMORY_ENABLED": "false",
            "CURATE_SOURCES": "false",
            "MAX_ITERATIONS": "3",
            "WORKING_MEMORY_LEDGER": "true",
            "WORKING_MEMORY_RETRY": "true",
            "WORKING_MEMORY_QUERY_VARIANTS": "true",
            "WORKING_MEMORY_PLAN_COVERAGE": "false",
            "WORKING_MEMORY_LEDGER_SEMANTIC": "true",
            "WORKING_MEMORY_WEAK_EVIDENCE": "true",
            "WORKING_MEMORY_LLM_REWRITE": "true" if mode == "on" else "false",
            "NO_PROXY": "localhost,127.0.0.1,::1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
        }
    )
    return env


def stop_proc(proc) -> None:
    if proc is None:
        return
    try:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    except Exception:
        pass


def start_dossier(env: dict[str, str]):
    work_dir = WORK / "dossier"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    log = open(WORK / "dossier_server.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [
            PYTHON,
            str(HERE / "p142_b_dossier_server.py"),
            "--frozen",
            str(FROZEN),
            "--work",
            str(work_dir),
            "--port",
            str(DOSSIER_PORT),
        ],
        cwd=str(ROOT),
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    if not wait_http(f"http://127.0.0.1:{DOSSIER_PORT}/healthz", 30):
        proc.terminate()
        raise RuntimeError("dossier server not ready")
    return proc


def worker_main(args) -> int:
    import gpt_researcher.stages.researcher as researcher_module
    from gpt_researcher import GPTResearcher

    tasks = json.loads((FROZEN / "tasks.json").read_text(encoding="utf-8"))["tasks"]
    task = next((item for item in tasks if item["task_id"] == args.task_id), None)
    if task is None:
        raise SystemExit(f"unknown task {args.task_id}")
    fixed_sub_queries = [sq["text"] for sq in task["sub_questions"]]
    llm_log = Path(args.llm_log)
    llm_log.parent.mkdir(parents=True, exist_ok=True)
    if llm_log.exists():
        llm_log.unlink()
    spy_calls: list[dict[str, Any]] = []
    original_create = researcher_module.create_chat_completion
    rewrite_marker = "请把下面这个问题改写成最多 3 条适合网页检索的短查询"

    async def spy(**kwargs):
        started = time.time()
        messages = kwargs.get("messages") or []
        prompt_text = "\n".join(str(m.get("content", "")) for m in messages)
        is_rewrite = rewrite_marker in prompt_text
        record: dict[str, Any] = {
            "ts": started,
            "mode": args.mode,
            "run": args.run,
            "task_id": args.task_id,
            "model": kwargs.get("model"),
            "provider": kwargs.get("llm_provider"),
            "max_tokens": kwargs.get("max_tokens"),
            "is_rewrite": is_rewrite,
            "messages": messages if is_rewrite else [
                {"role": m.get("role"), "content": str(m.get("content", ""))[:200]}
                for m in messages
            ],
        }
        try:
            response = await original_create(**kwargs)
        except BaseException as exc:
            record.update(
                {
                    "elapsed_seconds": round(time.time() - started, 2),
                    "error": type(exc).__name__,
                    "response": None,
                }
            )
            with llm_log.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
            spy_calls.append(record)
            raise
        record.update(
            {
                "elapsed_seconds": round(time.time() - started, 2),
                "error": "",
                "response": response if is_rewrite else str(response)[:200],
            }
        )
        with llm_log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        spy_calls.append(record)
        return response

    researcher_module.create_chat_completion = spy
    started = time.perf_counter()
    researcher = None
    report = ""
    error = ""
    conduct_seconds = 0.0
    report_seconds = 0.0

    async def _execute():
        nonlocal researcher, report, error, conduct_seconds, report_seconds
        try:
            researcher = GPTResearcher(
                query=task["query"],
                report_type="research_report",
                config_path="default",
                verbose=False,
            )
            conductor = researcher.research_conductor

            async def fixed_plan(query, query_domains=None):
                return list(fixed_sub_queries)

            conductor.plan_research = fixed_plan
            conduct_started = time.perf_counter()
            await researcher.conduct_research()
            conduct_seconds = round(time.perf_counter() - conduct_started, 2)
            report_started = time.perf_counter()
            report = await researcher.write_report()
            report_seconds = round(time.perf_counter() - report_started, 2)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"

    try:
        asyncio.run(_execute())
    finally:
        researcher_module.create_chat_completion = original_create
    wall_seconds = round(time.perf_counter() - started, 2)
    rc = researcher.research_context if researcher is not None else None
    costs_getter = getattr(researcher, "get_costs", None) if researcher is not None else None
    costs = float(costs_getter() or 0.0) if callable(costs_getter) else 0.0
    rewrite_meta = rc.llm_rewrite_meta if rc is not None else None
    weak_meta = rc.weak_evidence_meta if rc is not None else None
    semantic_meta = rc.semantic_reuse_meta if rc is not None else None
    sub_states = []
    if rc is not None:
        for entry in rc.state.sub_queries:
            sub_states.append(
                {
                    "query": entry.text,
                    "status": entry.status,
                    "zero_reason": entry.zero_reason,
                    "recovered_by": entry.recovered_by,
                    "evidence_refs": list(entry.evidence_refs),
                }
            )
    head = subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
        capture_output=True, text=True, encoding="utf-8",
    ).stdout.strip()
    result = {
        "task_id": args.task_id,
        "task_query": task["query"],
        "fixed_sub_queries": fixed_sub_queries + [task["query"]],
        "mode": args.mode,
        "run": args.run,
        "date": date.today().isoformat(),
        "head": head,
        "model": {
            "name": (os.environ.get("OPENCODE_MODEL") or "").strip(),
            "provider": "openai",
            "base_url": (os.environ.get("OPENCODE_BASE_URL") or "").strip().rstrip("/"),
        },
        "wall_seconds": wall_seconds,
        "conduct_seconds": conduct_seconds,
        "report_seconds": report_seconds,
        "report_chars": len(report or ""),
        "costs_usd": round(costs, 6),
        "rewrite_meta": rewrite_meta,
        "weak_evidence_meta": weak_meta,
        "semantic_reuse_meta": semantic_meta,
        "sub_queries": sub_states,
        "llm_calls_observed": len(spy_calls),
        "rewrite_llm_calls": sum(1 for call in spy_calls if call.get("is_rewrite")),
        "llm_log": str(llm_log),
        "error": error,
    }
    result_path = Path(args.result_path)
    result_path.parent.mkdir(parents=True, exist_ok=True)
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("task_id", "mode", "run", "wall_seconds", "costs_usd", "error")}, ensure_ascii=False))
    return 0 if not error else 1


def parent_main(args) -> int:
    selection_path = HERE / "task_selection.json"
    task_id = args.task
    if not task_id:
        if not selection_path.is_file():
            raise SystemExit("缺少 task_selection.json；先运行 p142_a_select_task.py 或传 --task")
        selection = json.loads(selection_path.read_text(encoding="utf-8"))
        task_id = selection.get("selected_task") or ""
    if not task_id:
        raise SystemExit("未选出任务")
    base = load_env()
    if not wait_http("http://127.0.0.1:11434/api/tags", 10):
        raise SystemExit("Ollama 11434 不可用")
    from gpt_researcher.memory import Memory

    os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
    os.environ["EMBEDDING"] = "ollama:bge-m3"
    os.environ["OLLAMA_BASE_URL"] = base.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    for key in list(os.environ):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            os.environ.pop(key, None)
    Memory("ollama", "bge-m3").get_embeddings().embed_documents(["plan98 完整报告预热"])

    WORK.mkdir(parents=True, exist_ok=True)
    dossier_proc = start_dossier(base)
    runs: list[dict] = []
    total_cost = 0.0
    stopped_reason = ""
    try:
        # 交替顺序：off1, on1, off2, on2
        order = []
        for index in range(1, args.runs + 1):
            order.append(("off", index))
            order.append(("on", index))
        for mode, index in order:
            run_env = build_run_env(base, task_id, mode)
            result_path = WORK / f"{mode}_run{index}.json"
            llm_log = WORK / f"llm_calls_{mode}_run{index}.jsonl"
            log_path = WORK / f"{mode}_run{index}.log"
            with log_path.open("w", encoding="utf-8") as log:
                try:
                    proc = subprocess.run(
                        [
                            PYTHON,
                            str(Path(__file__).resolve()),
                            "--worker",
                            "--mode",
                            mode,
                            "--task-id",
                            task_id,
                            "--run",
                            str(index),
                            "--result-path",
                            str(result_path),
                            "--llm-log",
                            str(llm_log),
                        ],
                        cwd=str(ROOT),
                        env=run_env,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        timeout=1200,
                    )
                except subprocess.TimeoutExpired:
                    stopped_reason = f"worker {mode} run {index} 超时 1200 秒"
                    break
            if not result_path.is_file():
                stopped_reason = f"worker {mode} run {index} 未生成结果（退出码 {proc.returncode}）"
                break
            row = json.loads(result_path.read_text(encoding="utf-8"))
            runs.append(row)
            total_cost += float(row.get("costs_usd") or 0.0)
            if row.get("error"):
                stopped_reason = f"worker {mode} run {index} 异常：{row['error']}"
                break
            if total_cost > COST_STOP_USD:
                stopped_reason = f"总费用 {round(total_cost, 6)} 美元超过 {COST_STOP_USD} 美元上限"
                break
    finally:
        stop_proc(dossier_proc)

    on_runs = [row for row in runs if row.get("mode") == "on"]
    off_runs = [row for row in runs if row.get("mode") == "off"]
    on_wall = [float(row.get("wall_seconds") or 0.0) for row in on_runs]
    off_wall = [float(row.get("wall_seconds") or 0.0) for row in off_runs]
    on_costs = [float(row.get("costs_usd") or 0.0) for row in on_runs]
    off_costs = [float(row.get("costs_usd") or 0.0) for row in off_runs]
    on_wall_avg = sum(on_wall) / len(on_wall) if on_wall else 0.0
    off_wall_avg = sum(off_wall) / len(off_wall) if off_wall else 0.0
    on_cost_avg = sum(on_costs) / len(on_costs) if on_costs else 0.0
    off_cost_avg = sum(off_costs) / len(off_costs) if off_costs else 0.0
    summary = {
        "on_wall_avg_seconds": round(on_wall_avg, 2),
        "off_wall_avg_seconds": round(off_wall_avg, 2),
        "wall_increase_pct": (
            round((on_wall_avg - off_wall_avg) / off_wall_avg * 100.0, 2)
            if off_wall_avg > 0 else None
        ),
        "on_cost_avg_usd": round(on_cost_avg, 6),
        "off_cost_avg_usd": round(off_cost_avg, 6),
        "cost_increase_pct": (
            round((on_cost_avg - off_cost_avg) / off_cost_avg * 100.0, 2)
            if off_cost_avg > 0 else None
        ),
        "max_on_cost_usd": round(max(on_costs, default=0.0), 6),
        "total_cost_usd": round(total_cost, 6),
        "stopped_reason": stopped_reason,
    }
    first = runs[0] if runs else {}
    payload = {
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "task_id": task_id,
        "task_query": first.get("task_query", ""),
        "fixed_sub_queries": first.get("fixed_sub_queries", []),
        "model": first.get("model", {}),
        "date": first.get("date", ""),
        "head": first.get("head", ""),
        "order": [[row.get("mode"), row.get("run")] for row in runs],
        "runs": runs,
        "summary": summary,
    }
    (HERE / "full_report_result.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({"task_id": task_id, "summary": summary, "runs": len(runs)}, ensure_ascii=False, indent=1))
    return 0 if not stopped_reason else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--mode", choices=["on", "off"], default="off")
    parser.add_argument("--task-id", default="")
    parser.add_argument("--task", default="")
    parser.add_argument("--run", type=int, default=1)
    parser.add_argument("--runs", type=int, default=2)
    parser.add_argument("--result-path", default="")
    parser.add_argument("--llm-log", default="")
    args = parser.parse_args()
    if args.worker:
        return worker_main(args)
    return parent_main(args)


if __name__ == "__main__":
    raise SystemExit(main())
