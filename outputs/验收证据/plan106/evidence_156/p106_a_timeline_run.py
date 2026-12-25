# -*- coding: utf-8 -*-
"""plan/106 任务 6：用 PE02 固定材料跑一次完整研究，取每步耗时时间线。

做法沿用 plan102 的 p152_common（进程/环境/资料袋服务/网页套接字请求），
不改产品代码；输出写到本目录（run/、timeline.json、run_summary.json）。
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

import websockets

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PLAN102 = ROOT / "outputs" / "plan102" / "evidence_152"
sys.path.insert(0, str(PLAN102))

import p152_common as c  # noqa: E402

TASK = "PE02"
RESEARCH_ID = "plan106-pe02-timeline"
BACKEND_PORT = c.BACKEND_PORT


async def run_report_ws(query: str, research_id: str) -> dict:
    """普通研究报告走网页套接字（不是多智能体；计划 106 任务 6 要的是主研究流程的时间线）。"""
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
    async with websockets.connect(
        f"ws://127.0.0.1:{BACKEND_PORT}/ws", max_size=None, open_timeout=30
    ) as ws:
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
            if msg_type == "error" or (
                msg_type == "logs" and data.get("content") == "error"
            ):
                errors.append(data)
                break
    return {
        "wall_sec": round(time.time() - started, 1),
        "event_counts": event_counts,
        "errors": errors,
        "path_output": path_output,
        "payload": payload,
    }


def _task_query() -> str:
    tasks = json.loads((HERE / "inputs" / "frozen_tasks.json").read_text(encoding="utf-8"))
    for item in tasks["tasks"]:
        if item["task_id"] == TASK:
            return item["query"]
    raise RuntimeError("PE02 query not found")


def main() -> int:
    work = HERE / "run"
    work.mkdir(parents=True, exist_ok=True)
    env = c.build_env(
        {
            "RETRIEVER": "custom",
            "RETRIEVER_ENDPOINT": f"http://127.0.0.1:{c.DOSSIER_PORT}/search",
            "RETRIEVER_ARG_TASK": TASK,
            "MAX_ITERATIONS": "3",
            "CURATE_SOURCES": "false",
            "WORKING_MEMORY_TASK_MEMORY": "true",
            "WORKING_MEMORY_SESSION_REUSE": "true",
            "REPORT_STORE_PATH": str(work / "reports.json"),
            "TASK_MEMORY_STORE_PATH": str(work / "task_memory.json"),
            "MULTI_AGENTS_TASK_PATH": str(work / "multi_agents_task.json"),
        }
    )
    c.write_store(work / "task_memory.json", {})
    c.write_store(work / "reports.json", {})
    c.prepare_task_config(work)
    ollama_proc = None
    dossier_proc = None
    backend_proc = None
    started = time.time()
    summary: dict = {
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "task": TASK,
        "research_id": RESEARCH_ID,
        "model": c.model_info(env),
        "commit": subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(ROOT), capture_output=True, text=True
        ).stdout.strip(),
    }
    try:
        ollama_proc = c.ensure_ollama(env, work)
        dossier_proc = c.start_dossier(env, work)
        backend_proc = c.start_backend(env, work, "backend.log")
        ws = asyncio.run(run_report_ws(_task_query(), RESEARCH_ID))
        summary["ws"] = {
            "wall_sec": ws["wall_sec"],
            "event_counts": ws["event_counts"],
            "errors": ws["errors"],
            "path_output": ws["path_output"],
        }
        report = c.read_report_from_path(ws.get("path_output"))
        (HERE / "report.md").write_text(report, encoding="utf-8")
        # 任务日志与时间线：run_agent 写在 logs_handler.log_file 旁边
        outputs_dir = ROOT / "outputs"
        candidates = sorted(
            outputs_dir.glob(f"task_*_{RESEARCH_ID}*.json"),
            key=lambda p: p.stat().st_mtime,
        )
        if not candidates:
            candidates = sorted(
                outputs_dir.glob("task_*_timeline.json"), key=lambda p: p.stat().st_mtime
            )
        timeline_candidates = [
            p for p in outputs_dir.glob("task_*_timeline.json")
            if p.stat().st_mtime >= started - 5
        ]
        if timeline_candidates:
            latest = max(timeline_candidates, key=lambda p: p.stat().st_mtime)
            shutil.copyfile(latest, HERE / "timeline.json")
            summary["timeline_source"] = str(latest.relative_to(ROOT)).replace("\\", "/")
        summary["log_candidates"] = [
            str(p.relative_to(ROOT)).replace("\\", "/") for p in candidates[:5]
        ]
        summary["report_chars"] = len(report)
        summary["finished_at"] = datetime.now().isoformat(timespec="seconds")
        summary["wall_sec"] = round(time.time() - started, 1)
        (HERE / "run_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        print(json.dumps(
            {k: summary.get(k) for k in ("task", "model", "wall_sec", "report_chars", "timeline_source")},
            ensure_ascii=False,
        ))
        return 0 if report and not ws.get("errors") else 1
    except Exception as exc:  # noqa: BLE001
        summary["error"] = f"{type(exc).__name__}: {exc}"
        summary["wall_sec"] = round(time.time() - started, 1)
        (HERE / "run_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        raise
    finally:
        c.stop_proc(backend_proc)
        c.stop_proc(dossier_proc)
        c.stop_proc(ollama_proc)


if __name__ == "__main__":
    raise SystemExit(main())
