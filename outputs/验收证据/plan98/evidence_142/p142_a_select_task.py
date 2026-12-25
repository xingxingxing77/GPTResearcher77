# -*- coding: utf-8 -*-
"""plan/98 完整报告任务确定性预检（不调模型，只用本地资料袋 + bge-m3 嵌入）。

对现有 v5r2 冻结任务逐题：
  - 固定子查询取该题冻结的 sub_questions（再加原始 query，与完整报告路径一致）；
  - 跑产品检索 + 弱证据检出 + 语义复用（关闭改写与计划覆盖），确认哪些题在
    `_apply_gap_recovery` 后仍有 no_evidence/weak_evidence 缺口（即开启改写会被触发）；
  - 优先选择含 weak_evidence 剩余缺口的题，写出 task_selection.json。

用法：
    .venv/Scripts/python.exe p142_a_select_task.py
"""
from __future__ import annotations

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
DOSSIER_PORT = 8791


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


def apply_task_env(task_id: str) -> dict[str, str]:
    base = load_env()
    model = (base.get("OPENCODE_MODEL") or "deepseek-v4.1-flash").strip()
    base_url = (base.get("OPENCODE_BASE_URL") or "").strip().rstrip("/")
    api_key = (base.get("OPENCODE_API_KEY") or "").strip()
    updates = {
        "OPENAI_BASE_URL": base_url,
        "OPENAI_API_KEY": api_key,
        "FAST_LLM": f"openai:{model}",
        "SMART_LLM": f"openai:{model}",
        "STRATEGIC_LLM": f"openai:{model}",
        "FAST_TOKEN_LIMIT": "65536",
        "SMART_TOKEN_LIMIT": "65536",
        "STRATEGIC_TOKEN_LIMIT": "65536",
        "LLM_KWARGS": json.dumps({"max_tokens": 65536}, ensure_ascii=False),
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
        "WORKING_MEMORY_LLM_REWRITE": "false",
        "NO_PROXY": "localhost,127.0.0.1,::1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUNBUFFERED": "1",
    }
    for key, value in updates.items():
        os.environ[key] = str(value)
    for key in list(os.environ):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            os.environ.pop(key, None)
    return {"model": model, "base_url": base_url}


def start_dossier(env: dict[str, str]):
    work_dir = WORK / "precheck" / "dossier"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    log_path = WORK / "precheck" / "dossier_server.log"
    log = open(log_path, "w", encoding="utf-8")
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


async def inspect_task(task: dict) -> dict:
    import gpt_researcher.stages.researcher as researcher_module
    from gpt_researcher import GPTResearcher
    from gpt_researcher.stages.researcher import ResearchConductor

    task_id = task["task_id"]
    model_info = apply_task_env(task_id)
    llm_calls: list[dict[str, Any]] = []

    async def fail_if_called(**kwargs):
        llm_calls.append(
            {
                "model": kwargs.get("model"),
                "messages": kwargs.get("messages"),
            }
        )
        raise RuntimeError("precheck must not call LLM")

    original = researcher_module.create_chat_completion
    researcher_module.create_chat_completion = fail_if_called
    try:
        researcher = GPTResearcher(
            query=task["query"],
            report_type="research_report",
            config_path="default",
            verbose=False,
        )
        conductor = ResearchConductor(researcher)
        fixed_sub_queries = [sq["text"] for sq in task["sub_questions"]]

        async def fixed_plan(query, query_domains=None):
            return list(fixed_sub_queries)

        conductor.plan_research = fixed_plan
        started = time.perf_counter()
        await conductor._get_context_by_web_search(task["query"])
        seconds = round(time.perf_counter() - started, 2)
        rc = researcher.research_context
        states = {q.text: q for q in rc.state.sub_queries}
        entries = []
        remaining_gaps = []
        for query in fixed_sub_queries + [task["query"]]:
            entry = states.get(query)
            if entry is None:
                continue
            item = {
                "query": query,
                "status": entry.status,
                "zero_reason": entry.zero_reason,
                "recovered_by": entry.recovered_by,
                "attempts": entry.attempts,
                "evidence_refs": list(entry.evidence_refs),
            }
            entries.append(item)
            if entry.zero_reason in ("no_evidence", "weak_evidence"):
                remaining_gaps.append(item)
        weak_meta = rc.weak_evidence_meta or {}
        semantic_meta = rc.semantic_reuse_meta or {}
        return {
            "task_id": task_id,
            "query": task["query"],
            "fixed_sub_queries": fixed_sub_queries + [task["query"]],
            "model": model_info,
            "seconds": seconds,
            "entries": entries,
            "remaining_gaps": remaining_gaps,
            "weak_evidence_meta": weak_meta,
            "semantic_reuse_meta": semantic_meta,
            "llm_calls": llm_calls,
        }
    finally:
        researcher_module.create_chat_completion = original


def main() -> int:
    env = load_env()
    if not wait_http("http://127.0.0.1:11434/api/tags", 10):
        raise SystemExit("Ollama 11434 不可用；请先检查/启动 Ollama")
    os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
    os.environ["EMBEDDING"] = "ollama:bge-m3"
    os.environ["OLLAMA_BASE_URL"] = env.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    for key in list(os.environ):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            os.environ.pop(key, None)
    from gpt_researcher.memory import Memory

    Memory("ollama", "bge-m3").get_embeddings().embed_documents(["plan98 预检预热"])

    tasks = json.loads((FROZEN / "tasks.json").read_text(encoding="utf-8"))["tasks"]
    dossier_proc = start_dossier(env)
    rows = []
    try:
        for task in tasks:
            rows.append(asyncio.run(inspect_task(task)))
    finally:
        stop_proc(dossier_proc)

    weak_candidates = [
        row for row in rows
        if any(gap["zero_reason"] == "weak_evidence" for gap in row["remaining_gaps"])
    ]
    any_candidates = [row for row in rows if row["remaining_gaps"]]
    selected = weak_candidates[0] if weak_candidates else (any_candidates[0] if any_candidates else None)
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "dataset": "outputs/wm_eval_partial_v5r2/frozen",
        "method": "固定子查询=冻结 sub_questions+原 query；关闭改写与计划覆盖；本地资料袋 + bge-m3 嵌入；不调模型",
        "selected_task": selected["task_id"] if selected else "",
        "selection_reason": (
            "含 weak_evidence 剩余缺口" if selected in weak_candidates and selected is not None
            else ("含 no_evidence/weak_evidence 剩余缺口" if selected else "无任务触发缺口")
        ),
        "weak_candidates": [row["task_id"] for row in weak_candidates],
        "any_candidates": [row["task_id"] for row in any_candidates],
        "llm_calls_total": sum(len(row["llm_calls"]) for row in rows),
        "tasks": rows,
    }
    (HERE / "task_selection.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "selected_task": payload["selected_task"],
                "selection_reason": payload["selection_reason"],
                "weak_candidates": payload["weak_candidates"],
                "any_candidates": payload["any_candidates"],
                "llm_calls_total": payload["llm_calls_total"],
            },
            ensure_ascii=False,
            indent=1,
        )
    )
    ok = (
        selected is not None
        and any(gap["zero_reason"] == "weak_evidence" for gap in selected["remaining_gaps"])
        and payload["llm_calls_total"] == 0
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
