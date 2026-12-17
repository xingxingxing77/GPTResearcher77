# -*- coding: utf-8 -*-
"""plan/98 固定场景验收：沿用计划 97 的 8 个固定案例（弱证据检出、语义复用、有界改写、负例、强证据正常）。

用法：
    .venv/Scripts/python.exe p142_c_scenarios.py --mode formal
    .venv/Scripts/python.exe p142_c_scenarios.py --mode rewrite_off
    .venv/Scripts/python.exe p142_c_scenarios.py --mode baseline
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
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5r2" / "frozen"
WORK = HERE / "work"
_DEFAULT_PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
PYTHON = str(_DEFAULT_PYTHON if _DEFAULT_PYTHON.is_file() else Path("E:/GPT Researcher/.venv/Scripts/python.exe"))
STUB_PORT = 8791
EXPECTATIONS = json.loads((HERE / "expectations.json").read_text(encoding="utf-8"))

MODE_FLAGS = {
    "formal": {"weak": True, "rewrite": True},
    "rewrite_off": {"weak": True, "rewrite": False},
    "baseline": {"weak": False, "rewrite": False},
}
MODE_OUTPUT = {
    "formal": "scenarios_result.json",
    "rewrite_off": "rewrite_off_result.json",
    "baseline": "baseline_result.json",
}

_ORIGINAL_CREATE_CHAT = None
_CURRENT_CASE = {"id": "", "calls": []}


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


def apply_common_env(mode: str, case: dict) -> dict[str, str]:
    base = load_env()
    model = (base.get("OPENCODE_MODEL") or "deepseek-v4.1-flash").strip()
    base_url = (base.get("OPENCODE_BASE_URL") or "").strip().rstrip("/")
    api_key = (base.get("OPENCODE_API_KEY") or "").strip()
    flags = MODE_FLAGS[mode]
    llm_kwargs = {
        "max_tokens": 65536,
        "default_headers": {
            "x-opencode-session": f"gpt-researcher-plan98-{mode}-{case['id']}-{case['task']}",
            "User-Agent": "gpt-researcher/plan98",
        },
    }
    updates = {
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
        "RETRIEVER_ENDPOINT": f"http://127.0.0.1:{STUB_PORT}/search",
        "RETRIEVER_ARG_TASK": case["task"],
        "RETRIEVER_ARG_CASE": case["id"],
        "MEMORY_ENABLED": "false",
        "CURATE_SOURCES": "false",
        "MAX_ITERATIONS": "3",
        "WORKING_MEMORY_LEDGER": "true",
        "WORKING_MEMORY_RETRY": "true",
        "WORKING_MEMORY_QUERY_VARIANTS": "true",
        "WORKING_MEMORY_LEDGER_SEMANTIC": "true",
        "WORKING_MEMORY_WEAK_EVIDENCE": "true" if flags["weak"] else "false",
        "WORKING_MEMORY_LLM_REWRITE": "true" if flags["rewrite"] else "false",
        "NO_PROXY": "localhost,127.0.0.1,::1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUNBUFFERED": "1",
    }
    for key, value in updates.items():
        os.environ[key] = str(value)
    for key in list(os.environ):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            os.environ.pop(key, None)
    return {
        "model": model,
        "base_url": base_url,
        "provider": "openai",
        "flags": flags,
        "llm_kwargs": llm_kwargs,
    }


def log_count(path: Path) -> int:
    if not path.is_file():
        return 0
    return len([line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()])


def install_llm_spy(log_path: Path) -> None:
    global _ORIGINAL_CREATE_CHAT
    import gpt_researcher.stages.researcher as researcher_module

    if _ORIGINAL_CREATE_CHAT is None:
        _ORIGINAL_CREATE_CHAT = researcher_module.create_chat_completion

    async def spy(**kwargs):
        started = time.time()
        record: dict[str, Any] = {
            "ts": started,
            "case": _CURRENT_CASE["id"],
            "model": kwargs.get("model"),
            "provider": kwargs.get("llm_provider"),
            "temperature": kwargs.get("temperature"),
            "max_tokens": kwargs.get("max_tokens"),
            "messages": kwargs.get("messages"),
            "request_llm_kwargs": kwargs.get("llm_kwargs"),
        }
        try:
            response = await _ORIGINAL_CREATE_CHAT(**kwargs)
        except BaseException as exc:
            record.update(
                {
                    "elapsed_seconds": round(time.time() - started, 2),
                    "error": type(exc).__name__,
                    "response": None,
                }
            )
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
            _CURRENT_CASE["calls"].append(record)
            raise
        record.update(
            {
                "elapsed_seconds": round(time.time() - started, 2),
                "error": "",
                "response": response,
            }
        )
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        _CURRENT_CASE["calls"].append(record)
        return response

    researcher_module.create_chat_completion = spy


async def run_case(case: dict, mode: str, stub_log: Path) -> dict:
    from gpt_researcher import GPTResearcher
    from gpt_researcher.stages.researcher import ResearchConductor

    model_info = apply_common_env(mode, case)
    _CURRENT_CASE["id"] = case["id"]
    _CURRENT_CASE["calls"] = []
    retrieval_started = time.perf_counter()
    researcher = GPTResearcher(
        query=case["sub_queries"][0],
        report_type="research_report",
        config_path="default",
        verbose=False,
    )
    conductor = ResearchConductor(researcher)
    rc = researcher.research_context
    logs_before_retrieval = log_count(stub_log)
    contexts: list[str] = []
    for sub_query in case["sub_queries"]:
        ctx = await conductor._process_sub_query(sub_query, None, [])
        contexts.append(ctx or "")
    retrieval_seconds = round(time.perf_counter() - retrieval_started, 2)
    retrieval_requests = log_count(stub_log) - logs_before_retrieval

    def entry_state() -> dict:
        states = {q.text: q for q in rc.state.sub_queries}
        sources_by_id = {
            doc.citation_id: doc
            for doc in rc.sources
            if getattr(doc, "citation_id", None) is not None
        }
        out = {}
        for query, entry in states.items():
            out[query] = {
                "zero_reason": entry.zero_reason,
                "recovered_by": entry.recovered_by,
                "evidence_refs": list(entry.evidence_refs),
                "evidence_urls": [
                    str(getattr(sources_by_id.get(cid), "url", "") or "")
                    for cid in entry.evidence_refs
                ],
                "attempts": entry.attempts,
                "status": entry.status,
            }
        return out

    before_recovery = entry_state()
    contexts_before_chars = [len(item) for item in contexts]
    recovery_started = time.perf_counter()
    logs_before_recovery = log_count(stub_log)
    contexts_after = await conductor._apply_gap_recovery(
        list(case["sub_queries"]), list(contexts), None, []
    )
    recovery_seconds = round(time.perf_counter() - recovery_started, 2)
    recovery_requests = log_count(stub_log) - logs_before_recovery
    after_recovery = entry_state()
    contexts_after_chars = [len(item) for item in contexts_after]
    costs_getter = getattr(researcher, "get_costs", None)
    case_costs = float(costs_getter() or 0.0) if callable(costs_getter) else 0.0
    snapshot = rc.export_task_memory(
        research_id=f"plan98-{mode}-{case['id']}", session_id="plan98"
    )
    result = {
        "case": case,
        "mode": mode,
        "settings": model_info,
        "entries_before_recovery": before_recovery,
        "entries_after_recovery": after_recovery,
        "contexts_before_recovery_chars": contexts_before_chars,
        "contexts_after_chars": contexts_after_chars,
        "contexts_unchanged": contexts == contexts_after,
        "retrieval_seconds": retrieval_seconds,
        "recovery_seconds": recovery_seconds,
        "case_processing_seconds": round(retrieval_seconds + recovery_seconds, 2),
        "retrieval_requests_before_recovery": retrieval_requests,
        "recovery_retrieval_requests": recovery_requests,
        "llm_calls": list(_CURRENT_CASE["calls"]),
        "researcher_costs_usd": case_costs,
        "weak_evidence_meta": rc.weak_evidence_meta,
        "semantic_reuse_meta": rc.semantic_reuse_meta,
        "llm_rewrite_meta": rc.llm_rewrite_meta,
        "snapshot": snapshot,
    }
    case_file = WORK / mode / "cases" / f"{case['id']}.json"
    case_file.parent.mkdir(parents=True, exist_ok=True)
    case_file.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result


def start_stub(mode: str, env: dict[str, str]):
    work_dir = WORK / mode / "stub"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    log_path = WORK / mode / "stub_server.log"
    log = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(
        [
            PYTHON,
            str(HERE / "p142_b_stub_server.py"),
            "--expectations",
            str(HERE / "expectations.json"),
            "--frozen",
            str(FROZEN),
            "--work",
            str(work_dir),
            "--port",
            str(STUB_PORT),
        ],
        cwd=str(ROOT),
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    if not wait_http(f"http://127.0.0.1:{STUB_PORT}/healthz", 30):
        proc.terminate()
        raise RuntimeError("stub server not ready")
    return proc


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


async def run_all(mode: str) -> dict:
    stub_log = WORK / mode / "stub" / "server.jsonl"
    results = []
    for case in EXPECTATIONS["cases"]:
        results.append(await run_case(case, mode, stub_log))
    return {
        "cases": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=sorted(MODE_FLAGS), default="formal")
    args = parser.parse_args()
    mode = args.mode
    (WORK / mode).mkdir(parents=True, exist_ok=True)
    env = load_env()
    if not wait_http("http://127.0.0.1:11434/api/tags", 10):
        raise SystemExit("Ollama 11434 不可用；请先检查/启动 Ollama")
    # 预热嵌入模型（不计入场景耗时）
    os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
    os.environ["EMBEDDING"] = "ollama:bge-m3"
    os.environ["OLLAMA_BASE_URL"] = env.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    for key in list(os.environ):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            os.environ.pop(key, None)
    from gpt_researcher.memory import Memory

    warm_started = time.time()
    Memory("ollama", "bge-m3").get_embeddings().embed_documents(["plan98 预热"])
    warmup_seconds = round(time.time() - warm_started, 2)

    stub_proc = start_stub(mode, env)
    llm_log = WORK / mode / "llm_calls.jsonl"
    if llm_log.exists():
        llm_log.unlink()
    install_llm_spy(llm_log)
    started_at = datetime.now().isoformat(timespec="seconds")
    run_started = time.perf_counter()
    try:
        payload = asyncio.run(run_all(mode))
    finally:
        stop_proc(stub_proc)
    run_seconds = round(time.perf_counter() - run_started, 2)
    cases = payload["cases"]
    first_settings = cases[0]["settings"] if cases else {}
    total_case_seconds = round(sum(row["case_processing_seconds"] for row in cases), 2)
    total_recovery_seconds = round(sum(row["recovery_seconds"] for row in cases), 2)
    total_retrieval_seconds = round(sum(row["retrieval_seconds"] for row in cases), 2)
    total_llm_calls = sum(len(row["llm_calls"]) for row in cases)
    total_costs = round(sum(row["researcher_costs_usd"] for row in cases), 6)
    head = subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
        capture_output=True, text=True, encoding="utf-8",
    ).stdout.strip()
    summary = {
        "started_at": started_at,
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "mode": mode,
        "head": head,
        "worktree": str(ROOT),
        "dataset": EXPECTATIONS["dataset"],
        "threshold_locked": EXPECTATIONS["locked_threshold"],
        "model": {
            "name": first_settings.get("model", ""),
            "provider": first_settings.get("provider", ""),
            "base_url": first_settings.get("base_url", ""),
            "note": "opencodego OpenAI 兼容端点；记录实际请求模型与日期",
        },
        "settings": first_settings,
        "warmup_seconds": warmup_seconds,
        "run_seconds": run_seconds,
        "total_case_processing_seconds": total_case_seconds,
        "total_retrieval_seconds": total_retrieval_seconds,
        "total_recovery_seconds": total_recovery_seconds,
        "total_llm_calls": total_llm_calls,
        "total_researcher_costs_usd": total_costs,
        "cases": cases,
    }
    out = HERE / MODE_OUTPUT[mode]
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(
        json.dumps(
            {
                "mode": mode,
                "run_seconds": run_seconds,
                "total_case_processing_seconds": total_case_seconds,
                "total_recovery_seconds": total_recovery_seconds,
                "total_llm_calls": total_llm_calls,
                "total_researcher_costs_usd": total_costs,
                "output": str(out),
            },
            ensure_ascii=False,
            indent=1,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
