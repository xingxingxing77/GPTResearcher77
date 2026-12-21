# -*- coding: utf-8 -*-
"""plan/108 任务 7：用 PE02 固定材料跑一次完整研究并加一次追问，取每类用途的时间线。

沿用 plan106 的 p106_a_timeline_run 与 plan102 的 p152_common（脚本与材料已复制到本目录，指纹见
inputs/copied_materials.json）；不改产品代码。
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
sys.path.insert(0, str(HERE))

import p152_common as c  # noqa: E402

TASK = "PE02"
RESEARCH_ID = "plan108-pe02-timeline"
BACKEND_PORT = c.BACKEND_PORT


async def run_report_ws(query: str, research_id: str) -> dict:
    """普通研究报告走网页套接字（不是多智能体；计划 108 要的是主研究流程的时间线）。"""
    payload = {
        "task": query,
        "report_type": "research_report",
        "report_source": "web",
        "tone": "Objective",
        "research_id": research_id,
        "session_id": research_id,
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


def _followup_question() -> str:
    exp = json.loads((HERE / "inputs" / "expectations_pe02.json").read_text(encoding="utf-8"))
    return exp["tasks"]["PE02"]["questions"][0]["question"]


def _model_usage(timeline: dict) -> list[dict]:
    return list(timeline.get("model") or [])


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
        # 一次追问（题目取自冻结的 PE02 追问集）
        question = _followup_question()
        followup = c.chat_once(
            report, question, research_id=RESEARCH_ID, session_id=RESEARCH_ID
        )
        (HERE / "followup_call.json").write_text(
            json.dumps(followup, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        summary["followup"] = {
            "question": question,
            "status_code": followup.get("status_code"),
            "latency_sec": followup.get("latency_sec"),
            "answer": c.chat_answer(followup)[:500],
            "metadata": c.chat_metadata(followup),
        }
        # 任务日志与时间线：run_agent 写在 logs_handler.log_file 旁边
        outputs_dir = ROOT / "outputs"
        timeline_candidates = [
            p for p in outputs_dir.glob("task_*_timeline.json")
            if p.stat().st_mtime >= started - 5
        ]
        if timeline_candidates:
            latest = max(timeline_candidates, key=lambda p: p.stat().st_mtime)
            shutil.copyfile(latest, HERE / "timeline.json")
            summary["timeline_source"] = str(latest.relative_to(ROOT)).replace("\\", "/")
            timeline = json.loads(latest.read_text(encoding="utf-8"))
            summary["model_by_purpose"] = _model_usage(timeline)
        summary["project_files"] = [
            str(p.relative_to(ROOT)).replace("\\", "/")
            for p in sorted(outputs_dir.glob("task_*.json"), key=lambda p: p.stat().st_mtime)[-10:]
        ]
        summary["report_chars"] = len(report)
        summary["finished_at"] = datetime.now().isoformat(timespec="seconds")
        summary["wall_sec"] = round(time.time() - started, 1)
        (HERE / "run_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        print(json.dumps(
            {
                k: summary.get(k)
                for k in ("task", "model", "wall_sec", "report_chars", "timeline_source", "model_by_purpose")
            },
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
