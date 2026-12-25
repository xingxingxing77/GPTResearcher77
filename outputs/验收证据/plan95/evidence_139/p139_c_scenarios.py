# -*- coding: utf-8 -*-
"""plan/95 固定场景验收：别名/同义救回、资料真缺负例、正常无缺口；不调聊天模型。

真实组件：本地资料袋服务 + 现有 v5r2 冻结文档 + 真实 bge-m3 嵌入 + ResearchConductor。
用法：--baseline 关闭语义复用开关（记录改动前基线），默认开启（正式验收）。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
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
WORK = HERE / "work"
PYTHON = str(ROOT / ".venv" / "Scripts" / "python.exe")
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5r2" / "frozen"
DOSSIER_PORT = 8786
OLLAMA_EXE = Path("C:/Users/LUBIYUE/AppData/Local/Programs/Ollama/ollama.exe")
EXPECTATIONS = json.loads((HERE / "expectations.json").read_text(encoding="utf-8"))

TASKS_RAW = json.loads((FROZEN / "tasks.json").read_text(encoding="utf-8"))["tasks"]
TASKS = {task["task_id"]: task for task in TASKS_RAW}
TASK_DOCS = {
    task_id: [entry["doc_id"] for entry in task.get("dossier", []) if isinstance(entry, dict)]
    for task_id, task in TASKS.items()
}


def wait_http(url: str, timeout_s: int) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            if httpx.get(url, timeout=3, trust_env=False).status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(1.5)
    return False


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


def base_env() -> dict[str, str]:
    values = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}
    env = os.environ.copy()
    for key in list(env):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            env.pop(key, None)
    env.update(values)
    env["NO_PROXY"] = "localhost,127.0.0.1,::1"
    return env


def ensure_ollama(env: dict[str, str]):
    if wait_http("http://127.0.0.1:11434/api/tags", 3):
        return None
    log = open(WORK / "ollama_serve.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [str(OLLAMA_EXE), "serve"], cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT
    )
    if not wait_http("http://127.0.0.1:11434/api/tags", 120):
        raise RuntimeError("ollama not ready")
    return proc


def start_dossier(env: dict[str, str]):
    (WORK / "dossier").mkdir(parents=True, exist_ok=True)
    log = open(WORK / "dossier_server.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [
            PYTHON, str(HERE / "p139_b_dossier_server.py"),
            "--frozen", str(FROZEN),
            "--work", str(WORK / "dossier"),
            "--port", str(DOSSIER_PORT),
        ],
        cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT,
    )
    if not wait_http(f"http://127.0.0.1:{DOSSIER_PORT}/healthz", 60):
        raise RuntimeError("dossier server not ready")
    return proc


def inject(task: str, mode: str, docs: list[str] | None = None) -> None:
    params: dict[str, Any] = {"task": task, "mode": mode}
    if docs:
        params["docs"] = ",".join(docs)
    httpx.get(
        f"http://127.0.0.1:{DOSSIER_PORT}/inject", params=params, timeout=10, trust_env=False
    ).raise_for_status()


def log_count() -> int:
    path = WORK / "dossier" / "server.jsonl"
    if not path.is_file():
        return 0
    return len([line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()])


def set_case_env(task: str, semantic_enabled: bool) -> None:
    values = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}
    os.environ["OLLAMA_BASE_URL"] = values.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
    os.environ["EMBEDDING"] = "ollama:bge-m3"
    os.environ["RETRIEVER"] = "custom"
    os.environ["RETRIEVER_ENDPOINT"] = f"http://127.0.0.1:{DOSSIER_PORT}/search"
    os.environ["RETRIEVER_ARG_TASK"] = task
    os.environ["MEMORY_ENABLED"] = "false"
    os.environ["CURATE_SOURCES"] = "false"
    os.environ["MAX_ITERATIONS"] = "3"
    os.environ["WORKING_MEMORY_LEDGER"] = "true"
    os.environ["WORKING_MEMORY_RETRY"] = "true"
    os.environ["WORKING_MEMORY_QUERY_VARIANTS"] = "true"
    os.environ["WORKING_MEMORY_LEDGER_SEMANTIC"] = "true" if semantic_enabled else "false"
    for key in list(os.environ):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            os.environ.pop(key, None)


async def run_case(case: dict, semantic_enabled: bool) -> dict:
    from gpt_researcher import GPTResearcher
    from gpt_researcher.stages.researcher import ResearchConductor, _plan_variant_retries

    task = case["task"]
    set_case_env(task, semantic_enabled)
    researcher = GPTResearcher(
        query=case.get("gap_query") or case["task"],
        report_type="research_report",
        config_path="default",
        verbose=False,
    )
    conductor = ResearchConductor(researcher)
    rc = researcher.research_context
    result: dict[str, Any] = {"case": case, "semantic_enabled": semantic_enabled}
    inject(task, "clear")
    try:
        if case["kind"] in ("alias", "negative"):
            seed_ctx = await conductor._process_sub_query(case["seed_query"], None, [])
            entries = {q.text: q for q in rc.state.sub_queries}
            seed_entry = entries.get(case["seed_query"])
            result["seed_evidence_refs"] = list(seed_entry.evidence_refs) if seed_entry else []
            result["seed_context_chars"] = len(seed_ctx or "")

            inject(task, "exclude_doc", TASK_DOCS[task])
            gap_start = log_count()
            gap_ctx = await conductor._process_sub_query(case["gap_query"], None, [])
            gap_entry = {q.text: q for q in rc.state.sub_queries}.get(case["gap_query"])
            result["gap_zero_reason_before_l2"] = gap_entry.zero_reason if gap_entry else None
            result["gap_evidence_refs_before_l2"] = (
                list(gap_entry.evidence_refs) if gap_entry else None
            )

            # 规则变体补查（与产品同顺序）：仍排除全部文档，保持缺口
            states = {q.text: q for q in rc.state.sub_queries}
            variant_retries = _plan_variant_retries(
                [case["seed_query"], case["gap_query"]], states, rc.state.core_query, max_gaps=3
            )
            for index, sub_query, variants in variant_retries:
                for variant in variants:
                    current = {
                        q.text: q for q in rc.state.sub_queries
                    }.get(sub_query)
                    if (
                        current is None
                        or current.zero_reason != "no_evidence"
                        or current.attempts >= 3
                    ):
                        break
                    current.variant_queries.append(variant)
                    retry_ctx = await conductor._process_sub_query(
                        sub_query,
                        None,
                        [],
                        state_text=sub_query,
                        search_query=variant,
                    )
                    if retry_ctx:
                        gap_ctx = retry_ctx
                        break
            result["gap_retrieval_requests"] = log_count() - gap_start

            inject(task, "clear")
            before_l2 = log_count()
            context = await conductor._apply_semantic_gap_reuse(
                [case["seed_query"], case["gap_query"]],
                [seed_ctx or "", gap_ctx or ""],
            )
            result["l2_retrieval_delta"] = log_count() - before_l2
            gap_entry = {q.text: q for q in rc.state.sub_queries}.get(case["gap_query"])
            result["gap_zero_reason_after_l2"] = gap_entry.zero_reason if gap_entry else None
            result["recovered_by"] = gap_entry.recovered_by if gap_entry else None
            result["gap_evidence_refs_after_l2"] = (
                list(gap_entry.evidence_refs) if gap_entry else None
            )
            result["gap_context_chars_after_l2"] = len(context[1] or "")
            result["gap_context_after_l2"] = (context[1] or "")[:500]
        else:
            contexts = []
            for query in case["sub_queries"]:
                ctx = await conductor._process_sub_query(query, None, [])
                contexts.append(ctx or "")
            before_l2 = log_count()
            new_contexts = await conductor._apply_semantic_gap_reuse(
                list(case["sub_queries"]), list(contexts)
            )
            result["l2_retrieval_delta"] = log_count() - before_l2
            result["contexts_before_chars"] = [len(item) for item in contexts]
            result["contexts_after_chars"] = [len(item) for item in new_contexts]
            result["contexts_unchanged"] = contexts == new_contexts
            result["normal_context_nonempty"] = all(bool(item.strip()) for item in contexts)
        result["semantic_reuse_meta"] = rc.semantic_reuse_meta
        snapshot = rc.export_task_memory(research_id=f"plan95-{case['id']}")
        (HERE / f"case_{case['id']}_snapshot.json").write_text(
            json.dumps(snapshot, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        (HERE / f"case_{case['id']}.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        return result
    finally:
        inject(task, "clear")


async def run_all(semantic_enabled: bool) -> dict:
    results = []
    for case in EXPECTATIONS["cases"]:
        results.append(await run_case(case, semantic_enabled))
    summary = {
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "semantic_enabled": semantic_enabled,
        "threshold_locked": EXPECTATIONS["locked_threshold"],
        "cases": results,
    }
    out_name = "scenarios_result.json" if semantic_enabled else "baseline_result.json"
    (HERE / out_name).write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", action="store_true")
    args = parser.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    env = base_env()
    ollama_proc = ensure_ollama(env)
    dossier_proc = None
    try:
        dossier_proc = start_dossier(env)
        # 预热嵌入模型，避免首次加载超过产品 20 秒超时（健康检查一部分）
        warmup = {"started": time.time()}
        from gpt_researcher.memory import Memory

        os.environ["OLLAMA_BASE_URL"] = env.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
        os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
        embeddings = Memory("ollama", "bge-m3").get_embeddings()
        started = time.time()
        embeddings.embed_documents(["预热检查"])
        warmup = {"seconds": round(time.time() - started, 2)}
        (HERE / "health_warmup.json").write_text(
            json.dumps({"date": datetime.now().isoformat(timespec="seconds"), "embedding_warmup": warmup, "dossier": 200}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        summary = asyncio.run(run_all(not args.baseline))
        print(json.dumps(summary, ensure_ascii=False, indent=1))
        return 0
    finally:
        stop_proc(dossier_proc)
        stop_proc(ollama_proc)


if __name__ == "__main__":
    raise SystemExit(main())
