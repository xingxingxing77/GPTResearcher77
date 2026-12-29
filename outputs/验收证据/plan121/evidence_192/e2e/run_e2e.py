#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""领域卷剔除侧端到端 A/B 实测：每道题分别在 EVIDENCE_RELEVANCE=on（默认）与 =off 下跑完整研究+报告，比较上下文与报告是否含答案要点。

只读产品代码、不改产品；复用 evidence_188 工装（p188_common 的端口/启动/环境与资料袋服务器）。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
import shutil
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]
sys.path.insert(0, str(ROOT))
E188 = ROOT / "outputs" / "统一验证" / "同开检查" / "evidence_188"
sys.path.insert(0, str(E188))
import p188_common as c  # noqa: E402

EXAM = ROOT / "outputs" / "考卷" / "工作记忆" / "领域卷" / "frozen"
OUT = HERE / "results"
TASKS = ["DM103", "DM104", "DM108"]


def load_tasks():
    data = json.loads((EXAM / "tasks.json").read_text(encoding="utf-8"))
    return {t["task_id"]: t for t in data["tasks"]}



def run_ws(query: str, research_id: str, session_id: str, timeout_s: int = 1500) -> dict:
    import websockets
    payload = {"task": query, "report_type": "research_report", "report_source": "web", "tone": "Objective",
               "research_id": research_id, "session_id": session_id}
    started = time.time()
    event_counts: dict[str, int] = {}
    errors = []
    path_output = None
    async def _run():
        nonlocal path_output
        async with websockets.connect(f"ws://127.0.0.1:{c.BACKEND_PORT}/ws", max_size=None, open_timeout=30) as ws:
            await ws.send("start " + json.dumps(payload, ensure_ascii=False))
            deadline = time.time() + timeout_s
            while time.time() < deadline:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=60)
                except asyncio.TimeoutError:
                    try:
                        await ws.send("ping")
                    except Exception:
                        pass
                    continue
                if raw == "pong":
                    continue
                try:
                    data = json.loads(raw)
                except Exception:
                    event_counts["unparsed"] = event_counts.get("unparsed", 0) + 1
                    continue
                mt = str(data.get("type") or "no_type")
                event_counts[mt] = event_counts.get(mt, 0) + 1
                if mt == "path":
                    path_output = data.get("output")
                    break
                if mt == "error" or (mt == "logs" and data.get("content") == "error"):
                    errors.append(data)
                    break
    asyncio.run(_run())
    return {"wall_sec": round(time.time() - started, 1), "event_counts": event_counts,
            "errors": errors, "path_output": path_output, "payload": payload}

def run_one(mode: str, task: dict, work: Path, dossier_port: int) -> dict:
    out = OUT / f"{task['task_id']}_{mode}"
    out.mkdir(parents=True, exist_ok=True)
    extra = {
        "RETRIEVER": "custom",
        "RETRIEVER_ENDPOINT": f"http://127.0.0.1:{dossier_port}/search",
        "RETRIEVER_ARG_TASK": task["task_id"],
        "MAX_ITERATIONS": "3",
        "CURATE_SOURCES": "false",
        "TASK_MEMORY_STORE_PATH": str(work / "task_memory.json"),
        "REPORT_STORE_PATH": str(work / "reports.json"),
        "MULTI_AGENTS_TASK_PATH": str(work / "multi_agents_task.json"),
        "WORKING_MEMORY_LEDGER": "false",
        "WORKING_MEMORY_TASK_MEMORY": "false",
        "WORKING_MEMORY_SESSION_REUSE": "false",
        "WORKING_MEMORY_LEDGER_SEMANTIC": "false",
        "WORKING_MEMORY_WEAK_EVIDENCE": "false",
        "WORKING_MEMORY_LLM_REWRITE": "false",
        "MEMORY_ENABLED": "false",
        "MEMORY_LLM_GATE": "false",
        "TAVILY_API_KEY": "",
        "EVIDENCE_RELEVANCE": "on" if mode != "off" else "off",
        "EVIDENCE_RELEVANCE_DROP": "on" if mode == "drop" else "off",
    }
    work.mkdir(parents=True, exist_ok=True)
    (work / "task_memory.json").write_text("{}", encoding="utf-8")
    (work / "reports.json").write_text("{}", encoding="utf-8")
    c.prepare_task_config(work)
    env = c.build_env(extra)
    row = {"task_id": task["task_id"], "mode": mode, "query": task["query"], "model": c.model_info(env),
           "started_at": datetime.now().isoformat(timespec="seconds")}
    proc = c.start_backend(env, work, f"backend_{task['task_id']}_{mode}.log")
    try:
        ws = run_ws(task["query"], f"evrel-{task['task_id']}-{mode}", f"evrel-{task['task_id']}-{mode}")
        report = c.read_report_from_path(ws.get("path_output"))
        (out / "report.md").write_text(report, encoding="utf-8")
        # pull context and task log
        logs = sorted((ROOT / "outputs").glob("task_*.json"), key=lambda p: p.stat().st_mtime)
        task_log_path = None
        for p in reversed(logs):
            if p.name.endswith("_timeline.json"):
                continue
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                content = d.get("content") or {}
                if isinstance(content, dict) and str(content.get("query") or "").strip() == task["query"].strip():
                    task_log_path = p
                    break
            except Exception:
                continue
        context = ""
        relevance = None
        if task_log_path is not None:
            shutil.copyfile(task_log_path, out / "task_log.json")
            d = json.loads(task_log_path.read_text(encoding="utf-8"))
            content = d.get("content") or {}
            context = str(content.get("context") or "")
            events = d.get("events") or []
            for ev in events:
                if isinstance(ev, dict) and ev.get("event") in ("context.evidence_relevance", "evidence_relevance"):
                    relevance = ev
        (out / "context.txt").write_text(context, encoding="utf-8")
        row.update({"ws": ws, "context_chars": len(context), "report_chars": len(report),
                    "relevance_event": relevance, "task_log": str(task_log_path) if task_log_path else None})
        # fact checks
        facts = []
        for f in task.get("facts", []):
            names = f.get("aliases") or []
            in_ctx = any(a in context for a in names)
            in_rep = any(a in report for a in names)
            facts.append({"id": f["id"], "doc": f.get("doc"), "aliases": names[:3],
                          "in_context": in_ctx, "in_report": in_rep})
        distractors = []
        for d in task.get("distractor_facts", []):
            names = d.get("aliases") or []
            distractors.append({"id": d["id"], "aliases": names[:2],
                                "in_context": any(a in context for a in names),
                                "in_report": any(a in report for a in names)})
        row.update({"facts": facts, "distractors": distractors,
                    "facts_in_context": sum(1 for x in facts if x["in_context"]),
                    "facts_in_report": sum(1 for x in facts if x["in_report"]),
                    "facts_total": len(facts),
                    "distractors_in_report": sum(1 for x in distractors if x["in_report"])})
        (out / "run.json").write_text(json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps({k: row[k] for k in ("task_id", "mode", "context_chars", "report_chars",
                                              "facts_in_context", "facts_in_report", "facts_total",
                                              "distractors_in_report")}, ensure_ascii=False), flush=True)
        return row
    finally:
        c.stop_proc(proc)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    tasks = load_tasks()
    env0 = c.build_env({"MEMORY_ENABLED": "false"})
    # ensure ollama
    ollama_proc = c.ensure_ollama(env0, HERE)
    dossier_proc = None
    summary = {"date": datetime.now().isoformat(timespec="seconds"), "task_ids": TASKS, "runs": []}
    try:
        (HERE / "work_dossier").mkdir(parents=True, exist_ok=True)
        dlog = open(HERE / "work_dossier" / "dossier_server.log", "w", encoding="utf-8")
        dossier_proc = __import__("subprocess").Popen(
            [c.PYTHON, str(E188 / "p188_dossier_server.py"), "--frozen", str(EXAM),
             "--work", str(HERE / "work_dossier"), "--port", str(c.DOSSIER_PORT)],
            cwd=str(ROOT), env=env0, stdout=dlog, stderr=__import__("subprocess").STDOUT,
        )
        if not c.wait_http(f"http://127.0.0.1:{c.DOSSIER_PORT}/healthz", 60):
            c.stop_proc(dossier_proc)
            raise RuntimeError("dossier server not ready")
        for tid in TASKS:
            for mode in ("on", "off", "drop"):
                work = HERE / "work" / f"{tid}_{mode}"
                try:
                    r = run_one(mode, tasks[tid], work, c.DOSSIER_PORT)
                except Exception as exc:
                    r = {"task_id": tid, "mode": mode, "error": f"{type(exc).__name__}: {exc}"}
                    print(json.dumps(r, ensure_ascii=False), flush=True)
                summary["runs"].append(r)
    finally:
        c.stop_proc(dossier_proc)
        if ollama_proc is not None:
            c.stop_proc(ollama_proc)
    (OUT / "e2e_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
