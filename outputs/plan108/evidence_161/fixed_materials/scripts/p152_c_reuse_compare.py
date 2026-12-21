# -*- coding: utf-8 -*-
"""plan/102 步骤 5：同会话第二轮复用开/关对照（PE02、PE07 各 2 份报告）。不改产品。"""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import p152_common as c

HERE = c.HERE
INPUTS = HERE / "inputs"
RESULTS = HERE / "results"
EXPECTATIONS = HERE / "expectations.json"
PLAN101_EXPECTATIONS = INPUTS / "plan101_expectations.json"
if not PLAN101_EXPECTATIONS.is_file():
    # p152_a_prepare_inputs.py 首次写入时把目标名带上了 inputs/ 前缀，实际落在 inputs/inputs/。
    PLAN101_EXPECTATIONS = INPUTS / "inputs" / "plan101_expectations.json"


def _snapshot(exp: dict[str, Any], task: str, channel: str | None = None) -> dict[str, Any]:
    if channel is None:
        block = exp["tasks"][task]
    else:
        block = exp["channel_questions"][channel]
    snap = json.loads((HERE / block["snapshot"]).read_text(encoding="utf-8"))
    snap["research_id"] = block["research_id"]
    snap["session_id"] = block["session_id"]
    return snap


def _check_facts(report: str, facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for fact in facts:
        terms = [str(t) for t in (fact.get("key_terms") or []) if str(t).strip()]
        hits = {term: (term in report) for term in terms}
        rows.append(
            {
                "id": fact.get("id"),
                "fact": fact.get("fact"),
                "key_terms": terms,
                "hits": hits,
                "all_terms_present": bool(terms) and all(hits.values()),
                "any_term_present": any(hits.values()),
            }
        )
    return rows


def _run_one(
    task: str,
    mode: str,
    turn2_query: str,
    exp: dict[str, Any],
    env: dict[str, str],
    ollama_proc,
    dossier_proc,
) -> dict[str, Any]:
    work = HERE / "work" / "reuse" / task / mode
    out = RESULTS / "reuse" / task / mode
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    t1 = _snapshot(exp, task)
    t1_id = str(t1["research_id"])
    session_id = str(t1["session_id"])
    t2_id = f"plan102-{task.lower()}-t2-{mode}"
    c.write_store(work / "task_memory.json", {t1_id: t1})
    c.write_store(work / "reports.json", {})
    c.prepare_task_config(work)
    extra = {
        "RETRIEVER": "custom",
        "RETRIEVER_ENDPOINT": f"http://127.0.0.1:{c.DOSSIER_PORT}/search",
        "RETRIEVER_ARG_TASK": task,
        "MAX_ITERATIONS": "3",
        "CURATE_SOURCES": "false",
        "WORKING_MEMORY_TASK_MEMORY": "true",
        "WORKING_MEMORY_SESSION_REUSE": "true" if mode == "on" else "false",
        "REPORT_STORE_PATH": str(work / "reports.json"),
        "TASK_MEMORY_STORE_PATH": str(work / "task_memory.json"),
        "MULTI_AGENTS_TASK_PATH": str(work / "multi_agents_task.json"),
        # 同一批对照只切复用开关，其余默认开关保持一致
        "WORKING_MEMORY_LEDGER": "true",
        "WORKING_MEMORY_LEDGER_SEMANTIC": "true",
        "WORKING_MEMORY_LLM_REWRITE": "true",
    }
    run_env = c.build_env(extra)
    log_name = f"backend_{task}_{mode}.log"
    proc = None
    try:
        proc = c.start_backend(run_env, work, log_name)
        parent = t1_id if mode == "on" else None
        started = time.time()
        ws = __import__("asyncio").run(
            c.run_report_ws(
                turn2_query,
                t2_id,
                session_id,
                parent_research_id=parent,
            )
        )
        report = c.read_report_from_path(ws.get("path_output"))
        (out / "report.md").write_text(report, encoding="utf-8")
        snap = json.loads((work / "task_memory.json").read_text(encoding="utf-8")).get(t2_id)
        if isinstance(snap, dict):
            c.write_store(out / "snapshot.json", snap)
        facts = _check_facts(report, exp["tasks"][task].get("reuse_target_facts") or [])
        log_path = work / log_name
        result = {
            "task": task,
            "mode": mode,
            "t2_id": t2_id,
            "session_id": session_id,
            "parent_research_id_sent": parent,
            "query": turn2_query,
            "wall_sec": round(time.time() - started, 1),
            "ws": ws,
            "report_chars": len(report),
            "snapshot": c.snapshot_stats(snap),
            "facts": facts,
            "facts_all_present": sum(1 for f in facts if f["all_terms_present"]),
            "facts_any_present": sum(1 for f in facts if f["any_term_present"]),
            "model": c.model_info(run_env),
            "http_model_calls": c.count_http_calls(log_path),
            "research_cost_lines": c.research_costs(log_path),
            "fact_check_rounds": c.count_log_line(log_path, "正在核查汇总草稿中的事实"),
            "fact_check_passed": c.count_log_line(log_path, "草稿已通过事实核查"),
        }
        c.write_store(out / "run.json", result)
        return result
    except Exception as exc:  # noqa: BLE001
        result = {
            "task": task,
            "mode": mode,
            "t2_id": t2_id,
            "error": f"{type(exc).__name__}: {exc}",
            "http_model_calls": c.count_http_calls(work / log_name),
            "research_cost_lines": c.research_costs(work / log_name),
        }
        c.write_store(out / "run_error.json", result)
        raise
    finally:
        c.stop_proc(proc)


def main() -> int:
    exp = json.loads(EXPECTATIONS.read_text(encoding="utf-8"))
    plan101 = json.loads(PLAN101_EXPECTATIONS.read_text(encoding="utf-8"))
    RESULTS.mkdir(parents=True, exist_ok=True)
    (HERE / "work" / "reuse").mkdir(parents=True, exist_ok=True)
    env = c.build_env()
    started = time.time()
    summary: dict[str, Any] = {
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "model": c.model_info(env),
        "expectations_sha256": __import__("hashlib").sha256(EXPECTATIONS.read_bytes()).hexdigest(),
        "runs": [],
    }
    ollama_proc = None
    dossier_proc = None
    try:
        ollama_proc = c.ensure_ollama(env, HERE / "work" / "reuse")
        dossier_proc = c.start_dossier(env, HERE / "work" / "reuse")
        for task in ("PE02", "PE07"):
            query = str(plan101["tasks"][task]["turn2_query"])
            for mode in ("on", "off"):
                result = _run_one(task, mode, query, exp, env, ollama_proc, dossier_proc)
                summary["runs"].append(result)
                c.write_store(RESULTS / "reuse_runs.json", summary)
                print(json.dumps({
                    "task": task, "mode": mode, "report_chars": result["report_chars"],
                    "reuse": (result.get("snapshot") or {}).get("reuse"),
                    "facts_all_present": result["facts_all_present"],
                    "http_model_calls": result["http_model_calls"],
                }, ensure_ascii=False), flush=True)
    except Exception as exc:  # noqa: BLE001
        summary["error"] = f"{type(exc).__name__}: {exc}"
        c.write_store(RESULTS / "reuse_runs.json", summary)
        raise
    finally:
        summary["finished_at"] = datetime.now().isoformat(timespec="seconds")
        summary["wall_sec"] = round(time.time() - started, 1)
        c.write_store(RESULTS / "reuse_runs.json", summary)
        c.stop_proc(dossier_proc)
        c.stop_proc(ollama_proc)
    print(json.dumps({"runs": len(summary["runs"]), "wall_sec": summary["wall_sec"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
