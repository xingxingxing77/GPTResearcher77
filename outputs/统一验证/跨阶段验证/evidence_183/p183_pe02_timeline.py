# -*- coding: utf-8 -*-
"""计划 113/114 验收：PE02 固定材料跑 2 遍，读时间线对照改动前（计划 106 基线）。

- 用 plan102 的 p152_common 工装（后端 8100、资料袋 8790），不改产品。
- 输出：本目录 results/pe02_timeline_run{1,2}.json（含 timeline 快照与关键分段）。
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

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PLAN102 = ROOT / "outputs" / "plan102" / "evidence_152"
sys.path.insert(0, str(PLAN102))
import p152_common as c  # noqa: E402

TASK = "PE02"
FROZEN_TASKS = ROOT / "outputs" / "plan106" / "evidence_156" / "inputs" / "frozen_tasks.json"


async def run_report_ws(query: str, research_id: str) -> dict:
    payload = {
        "task": query,
        "report_type": "research_report",
        "report_source": "web",
        "tone": "Objective",
        "research_id": research_id,
    }
    started = time.time()
    event_counts: dict[str, int] = {}
    errors: list[dict] = []
    path_output = None
    import websockets

    async with websockets.connect(f"ws://127.0.0.1:{c.BACKEND_PORT}/ws", max_size=None, open_timeout=30) as ws:
        await ws.send("start " + json.dumps(payload, ensure_ascii=False))
        deadline = time.time() + 1800
        while time.time() < deadline:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=60)
            except asyncio.TimeoutError:
                try:
                    await ws.send("ping")
                except Exception:  # noqa: BLE001
                    pass
                continue
            if raw == "pong":
                continue
            try:
                data = json.loads(raw)
            except Exception:  # noqa: BLE001
                event_counts["unparsed"] = event_counts.get("unparsed", 0) + 1
                continue
            msg_type = str(data.get("type") or "no_type")
            event_counts[msg_type] = event_counts.get(msg_type, 0) + 1
            if msg_type == "path":
                path_output = data.get("output")
                break
            if msg_type == "error" or (msg_type == "logs" and data.get("content") == "error"):
                errors.append(data)
                break
    return {"wall_sec": round(time.time() - started, 1), "event_counts": event_counts, "errors": errors, "path_output": path_output, "payload": payload}


def task_query() -> str:
    tasks = json.loads(FROZEN_TASKS.read_text(encoding="utf-8"))
    for item in tasks["tasks"]:
        if item["task_id"] == TASK:
            return item["query"]
    raise RuntimeError("PE02 query not found")


def summarize_timeline(tl: dict) -> dict:
    steps = {x.get("step"): x for x in (tl.get("steps") or [])}
    model = {x.get("step"): x for x in (tl.get("model") or [])}
    def sec(name):
        return round(float((steps.get(name) or {}).get("total_seconds") or 0.0), 3)
    def msec(name):
        return round(float((model.get(name) or {}).get("total_seconds") or 0.0), 3)
    return {
        "total_seconds": tl.get("total_seconds"),
        "steps": {k: {"calls": v.get("calls"), "total_seconds": v.get("total_seconds")} for k, v in steps.items()},
        "model": {k: {"calls": v.get("calls"), "total_seconds": v.get("total_seconds"), "cost_usd": v.get("cost_usd")} for k, v in model.items()},
        "segments": {
            "agent_selection_seconds": sec("agent.selection"),
            "plan_warmup_search_seconds": sec("plan.warmup_search"),
            "plan_merged_seconds": sec("plan.merged"),
            "plan_sub_queries_seconds": sec("plan.sub_queries"),
            "plan_coverage_seconds": sec("plan.coverage"),
            "research_sub_query_seconds": sec("research.sub_query"),
            "report_write_seconds": sec("report.write"),
            "answer_coverage_seconds": sec("report.answer_coverage"),
            "model_calls_total": sum(int(x.get("calls") or 0) for x in (tl.get("model") or [])),
            "model_seconds_total": round(sum(float(x.get("total_seconds") or 0.0) for x in (tl.get("model") or [])), 3),
        },
    }


def main() -> int:
    results = HERE / "results"
    results.mkdir(parents=True, exist_ok=True)
    query = task_query()
    env = c.build_env(
        {
            "RETRIEVER": "custom",
            "RETRIEVER_ENDPOINT": f"http://127.0.0.1:{c.DOSSIER_PORT}/search",
            "RETRIEVER_ARG_TASK": TASK,
            "MAX_ITERATIONS": "3",
            "CURATE_SOURCES": "false",
            "WORKING_MEMORY_TASK_MEMORY": "true",
            "WORKING_MEMORY_SESSION_REUSE": "true",
        }
    )
    summary = {"date": datetime.now().date().isoformat(), "task": TASK, "model": c.model_info(env), "runs": []}
    ollama_proc = None
    dossier_proc = None
    backend_proc = None
    try:
        ollama_proc = c.ensure_ollama(env, HERE / "work")
        dossier_proc = c.start_dossier(env, HERE / "work")
        backend_proc = c.start_backend(env, HERE / "work", "backend_pe02.log")
        for run in (1, 2):
            work = HERE / "work" / f"run{run}"
            work.mkdir(parents=True, exist_ok=True)
            c.write_store(work / "task_memory.json", {})
            c.write_store(work / "reports.json", {})
            c.prepare_task_config(work)
            rid = f"plan113-114-pe02-timeline-r{run}"
            started = time.time()
            ws = asyncio.run(run_report_ws(query, rid))
            report = c.read_report_from_path(ws.get("path_output"))
            outputs_dir = ROOT / "outputs"
            timeline_candidates = [p for p in outputs_dir.glob("task_*_timeline.json") if p.stat().st_mtime >= started - 5]
            timeline = {}
            timeline_src = None
            if timeline_candidates:
                latest = max(timeline_candidates, key=lambda p: p.stat().st_mtime)
                timeline = json.loads(latest.read_text(encoding="utf-8"))
                timeline_src = str(latest.relative_to(ROOT)).replace("\\", "/")
                shutil.copyfile(latest, results / f"pe02_timeline_run{run}.json")
            row = {
                "run": run,
                "research_id": rid,
                "wall_sec": ws.get("wall_sec"),
                "errors": len(ws.get("errors") or []),
                "report_chars": len(report or ""),
                "timeline_source": timeline_src,
                "timeline": summarize_timeline(timeline) if timeline else None,
            }
            summary["runs"].append(row)
            (results / f"pe02_run{run}.json").write_text(json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8")
            print(json.dumps({"run": run, "wall_sec": row["wall_sec"], "errors": row["errors"], "report_chars": row["report_chars"], "segments": (row["timeline"] or {}).get("segments")}, ensure_ascii=False), flush=True)
        (results / "pe02_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
        return 0 if all(r["errors"] == 0 and r["report_chars"] > 0 for r in summary["runs"]) else 1
    finally:
        c.stop_proc(backend_proc)
        c.stop_proc(dossier_proc)
        c.stop_proc(ollama_proc)


if __name__ == "__main__":
    raise SystemExit(main())
