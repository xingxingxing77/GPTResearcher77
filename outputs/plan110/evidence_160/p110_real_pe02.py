# -*- coding: utf-8 -*-
"""plan/110 记录项：默认配置（Tavily）下真实 PE02 研究任务 1 次。

记录缺口原因分布、补查触发、memory.error 行数、时间线用途与费用；不改产品代码。
"""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import websockets
from dotenv import dotenv_values

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
import p152_common as c  # noqa: E402

TASK = "PE02"
RESEARCH_ID = "plan110-real-pe02"
BACKEND_PORT = 8106


async def run_report_ws(query: str, research_id: str, session_id: str) -> dict:
    payload = {
        "task": query,
        "report_type": "research_report",
        "report_source": "web",
        "tone": "Objective",
        "research_id": research_id,
        "session_id": session_id,
    }
    started = time.time()
    event_counts: dict[str, int] = {}
    errors: list[dict] = []
    path_output = None
    async with websockets.connect(
        f"ws://127.0.0.1:{BACKEND_PORT}/ws", max_size=None, open_timeout=30
    ) as ws:
        await ws.send("start " + json.dumps(payload, ensure_ascii=False))
        deadline = time.time() + 900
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
            msg_type = str(data.get("type") or "no_type")
            event_counts[msg_type] = event_counts.get(msg_type, 0) + 1
            if msg_type == "path":
                path_output = data.get("output")
                break
            if msg_type == "error" or (msg_type == "logs" and data.get("content") == "error"):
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
    tasks = json.loads((HERE / "fixed_materials" / "inputs" / "frozen_tasks.json").read_text(encoding="utf-8"))
    for item in tasks["tasks"]:
        if item["task_id"] == TASK:
            return item["query"]
    raise RuntimeError("PE02 query not found")


def main() -> int:
    work = HERE / "real_run"
    work.mkdir(parents=True, exist_ok=True)
    env = c.build_env(
        {
            "REPORT_STORE_PATH": str(work / "reports.json"),
            "TASK_MEMORY_STORE_PATH": str(work / "task_memory.json"),
            "MULTI_AGENTS_TASK_PATH": str(work / "multi_agents_task.json"),
            "WORKING_MEMORY_TASK_MEMORY": "true",
            "WORKING_MEMORY_SESSION_REUSE": "true",
        }
    )
    dotenv = dotenv_values(ROOT / ".env")
    env["TAVILY_API_KEY"] = (dotenv.get("TAVILY_API_KEY") or "").strip()
    for key in ("RETRIEVER", "RETRIEVER_ENDPOINT", "RETRIEVER_ARG_TASK"):
        env.pop(key, None)
    env["MEMORY_ENABLED"] = "false"
    env["NO_PROXY"] = "localhost,127.0.0.1,::1"
    c.BACKEND_PORT = BACKEND_PORT
    c.write_store(work / "task_memory.json", {})
    c.write_store(work / "reports.json", {})
    c.prepare_task_config(work)
    ollama_proc = None
    backend_proc = None
    started = time.time()
    summary: dict = {
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "task": TASK,
        "research_id": RESEARCH_ID,
        "query": _task_query(),
        "config": {
            "RETRIEVER": "(unset -> default tavily)",
            "MEMORY_ENABLED": "false",
            "TAVILY_API_KEY": "present (.env)" if env["TAVILY_API_KEY"] else "EMPTY",
            "model": c.model_info(env),
        },
        "commit": subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(ROOT), capture_output=True, text=True
        ).stdout.strip(),
    }
    try:
        ollama_proc = c.ensure_ollama(env, work)
        backend_proc = c.start_backend(env, work, "backend.log")
        ws = asyncio.run(run_report_ws(_task_query(), RESEARCH_ID, RESEARCH_ID))
        summary["ws"] = {
            "wall_sec": ws["wall_sec"],
            "event_counts": ws["event_counts"],
            "errors": ws["errors"],
            "path_output": ws["path_output"],
        }
        report = c.read_report_from_path(ws.get("path_output"))
        (work / "report.md").write_text(report, encoding="utf-8")
        summary["report"] = {
            "chars": len(report),
            "refused": bool(report and "未能为" in report and "收集到任何来源材料" in report),
            "prefix": report[:400],
        }
        # task memory snapshot
        try:
            store = json.loads((work / "task_memory.json").read_text(encoding="utf-8"))
        except Exception:
            store = {}
        snap = store.get(RESEARCH_ID) if isinstance(store, dict) else None
        if not isinstance(snap, dict) and isinstance(store, dict) and store:
            snap = next(iter(store.values()))
        (work / "task_memory_snapshot.json").write_text(
            json.dumps(snap or {}, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        sub_queries = (snap or {}).get("sub_queries") or []
        dist: dict[str, int] = {}
        for sq in sub_queries:
            key = str(sq.get("zero_reason") or "(none)")
            dist[key] = dist.get(key, 0) + 1
        summary["task_memory"] = {
            "present": isinstance(snap, dict),
            "store_keys": list(store.keys()) if isinstance(store, dict) else [],
            "zero_reason_distribution": dist,
            "sub_queries": [
                {
                    "query_id": sq.get("query_id"),
                    "text": str(sq.get("text") or "")[:120],
                    "status": sq.get("status"),
                    "zero_reason": sq.get("zero_reason"),
                    "recovered_by": sq.get("recovered_by"),
                    "evidence_refs": len(sq.get("evidence_refs") or []),
                }
                for sq in sub_queries
            ],
            "evidence_count": len((snap or {}).get("evidence") or []),
            "truncated": (snap or {}).get("truncated"),
        }
        # logs: memory.error / variant trigger / errors
        log_text = (work / "backend.log").read_text(encoding="utf-8", errors="replace") if (work / "backend.log").is_file() else ""
        memory_error_lines = [ln for ln in log_text.splitlines() if "memory.error" in ln]
        variant_lines = [
            ln for ln in log_text.splitlines()
            if ("查询变体补查" in ln or "recovery.variants" in ln or "工作记忆补查" in ln)
        ]
        summary["logs"] = {
            "memory_error_lines": len(memory_error_lines),
            "memory_error_samples": memory_error_lines[:5],
            "variant_or_retry_trigger_lines": len(variant_lines),
            "variant_or_retry_samples": variant_lines[:10],
            "error_line_count": sum(1 for ln in log_text.splitlines() if " ERROR " in ln or "| ERROR" in ln),
        }
        # timeline: newest task_*_timeline.json in outputs after start
        outputs_dir = ROOT / "outputs"
        cands = [
            p for p in outputs_dir.glob("task_*_timeline.json")
            if p.stat().st_mtime >= started - 5
        ]
        timeline = None
        timeline_src = None
        if cands:
            latest = max(cands, key=lambda p: p.stat().st_mtime)
            timeline_src = str(latest.relative_to(ROOT)).replace("\\", "/")
            shutil.copyfile(latest, work / "timeline.json")
            timeline = json.loads(latest.read_text(encoding="utf-8"))
        if timeline:
            model_rows = timeline.get("model") or []
            summary["timeline"] = {
                "source": timeline_src,
                "task_id": timeline.get("task_id"),
                "total_seconds": timeline.get("total_seconds"),
                "model_calls": sum(int(r.get("calls") or 0) for r in model_rows),
                "model_seconds": round(sum(float(r.get("total_seconds") or 0.0) for r in model_rows), 4),
                "model_cost_usd": round(sum(float(r.get("cost_usd") or 0.0) for r in model_rows), 6),
                "by_purpose": [
                    {
                        "purpose": r.get("step"),
                        "calls": int(r.get("calls") or 0),
                        "total_seconds": float(r.get("total_seconds") or 0.0),
                        "failures": int(r.get("failures") or 0),
                        "cost_usd": float(r.get("cost_usd") or 0.0),
                    }
                    for r in model_rows
                ],
                "steps": timeline.get("steps") or [],
            }
        else:
            summary["timeline"] = {"source": None, "note": "未找到 task_*_timeline.json"}
        summary["model"] = c.model_info(env)
        summary["backend_http_model_calls"] = c.count_http_calls(work / "backend.log")
        summary["research_cost_lines"] = c.research_costs(work / "backend.log")
        summary["wall_sec"] = round(time.time() - started, 1)
        summary["finished_at"] = datetime.now().isoformat(timespec="seconds")
    except Exception as exc:
        summary["error"] = f"{type(exc).__name__}: {exc}"
        summary["wall_sec"] = round(time.time() - started, 1)
        summary["finished_at"] = datetime.now().isoformat(timespec="seconds")
    finally:
        c.stop_proc(backend_proc)
        c.stop_proc(ollama_proc)
    (HERE / "real_default_tavily_pe02.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({k: summary.get(k) for k in ("wall_sec", "error", "report", "task_memory", "logs")}, ensure_ascii=False)[:2000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
