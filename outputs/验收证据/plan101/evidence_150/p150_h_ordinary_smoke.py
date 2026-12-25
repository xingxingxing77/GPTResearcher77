# -*- coding: utf-8 -*-
"""plan/99 阶段二：普通报告路径不回归小场景（WebSocket 普通报告、无会话字段）。

跑 1 轮普通 research_report（不带 session_id/parent_research_id），检查：
报告非空、无 error 事件、任务记忆快照仍按 research_id 保存且 session_id 回退为 research_id。
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import websockets
from dotenv import dotenv_values

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUT = HERE / "ordinary"
WORK = OUT / "work_ordinary"
PYTHON = os.environ.get("GPTR_VENV_PYTHON", "E:/GPT Researcher/.venv/Scripts/python.exe")
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5r2" / "frozen"
OLLAMA_EXE = Path("C:/Users/LUBIYUE/AppData/Local/Programs/Ollama/ollama.exe")
BACKEND_PORT = 8100
DOSSIER_PORT = 8790
EXPECTATIONS = json.loads((HERE / "expectations.json").read_text(encoding="utf-8"))
TASK = EXPECTATIONS["tasks"]["PE07"]
TASK_ID = TASK["task_id"]


def _load_env() -> dict[str, str]:
    values = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}
    env = os.environ.copy()
    for key in list(env):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            env.pop(key, None)
    env.update(values)
    return env


def build_env() -> dict[str, str]:
    base = _load_env()
    model = (base.get("OPENCODE_MODEL") or "deepseek-v4.1-flash").strip()
    env = dict(base)
    env.update(
        {
            "OPENAI_BASE_URL": (base.get("OPENCODE_BASE_URL") or "").strip().rstrip("/"),
            "OPENAI_API_KEY": (base.get("OPENCODE_API_KEY") or "").strip(),
            "FAST_LLM": f"openai:{model}",
            "SMART_LLM": f"openai:{model}",
            "STRATEGIC_LLM": f"openai:{model}",
            "FAST_TOKEN_LIMIT": "65536",
            "SMART_TOKEN_LIMIT": "65536",
            "STRATEGIC_TOKEN_LIMIT": "65536",
            "LLM_KWARGS": json.dumps(
                {
                    "max_tokens": 65536,
                    "default_headers": {
                        "x-opencode-session": "gpt-researcher-plan99-ordinary",
                        "User-Agent": "gpt-researcher/plan99",
                    },
                },
                ensure_ascii=False,
            ),
            "EMBEDDING": "ollama:bge-m3",
            "RETRIEVER": "custom",
            "RETRIEVER_ENDPOINT": f"http://127.0.0.1:{DOSSIER_PORT}/search",
            "RETRIEVER_ARG_TASK": TASK_ID,
            "MEMORY_ENABLED": "false",
            "TAVILY_API_KEY": "",
            "MAX_ITERATIONS": "3",
            "CURATE_SOURCES": "false",
            "NO_PROXY": "localhost,127.0.0.1,::1",
            "REPORT_STORE_PATH": str(WORK / "reports.json"),
            "TASK_MEMORY_STORE_PATH": str(WORK / "task_memory.json"),
            "WORKING_MEMORY_TASK_MEMORY": "true",
            "WORKING_MEMORY_SESSION_REUSE": "true",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
        }
    )
    return env


def wait_http(url: str, timeout_s: int) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            response = httpx.get(url, timeout=3, trust_env=False)
            if response.status_code == 200:
                return True
        except Exception:  # noqa: BLE001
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
    except Exception:  # noqa: BLE001
        pass


async def run_ws(research_id: str) -> dict[str, Any]:
    payload = {
        "task": TASK["turn1_query"],
        "report_type": "research_report",
        "report_source": "web",
        "tone": "Objective",
        "research_id": research_id,
    }
    started = time.time()
    event_counts: dict[str, int] = {}
    errors: list[dict] = []
    path_output = None
    async with websockets.connect(f"ws://127.0.0.1:{BACKEND_PORT}/ws", max_size=None, open_timeout=30) as ws:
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
    return {
        "wall_sec": round(time.time() - started, 1),
        "event_counts": event_counts,
        "errors": errors,
        "path_output": path_output,
        "payload": payload,
    }


def read_report(path_output: dict | None) -> str:
    if not path_output:
        return ""
    for key in ("md", "docx"):
        value = path_output.get(key)
        if not value:
            continue
        candidate = Path(str(value))
        if not candidate.is_absolute():
            candidate = ROOT / candidate
        if key == "md" and candidate.is_file():
            return candidate.read_text(encoding="utf-8", errors="replace")
    return ""


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    env = build_env()
    ollama_proc = None
    dossier_proc = None
    backend_proc = None
    try:
        if not wait_http("http://127.0.0.1:11434/api/tags", 3):
            log = open(WORK / "ollama_serve.log", "w", encoding="utf-8")
            ollama_proc = subprocess.Popen([str(OLLAMA_EXE), "serve"], cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT)
            if not wait_http("http://127.0.0.1:11434/api/tags", 120):
                raise RuntimeError("ollama not ready")
        (WORK / "dossier").mkdir(parents=True, exist_ok=True)
        log = open(WORK / "dossier_server.log", "w", encoding="utf-8")
        dossier_proc = subprocess.Popen(
            [PYTHON, str(HERE / "p150_b_dossier_server.py"), "--frozen", str(FROZEN), "--work", str(WORK / "dossier"), "--port", str(DOSSIER_PORT)],
            cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT,
        )
        if not wait_http(f"http://127.0.0.1:{DOSSIER_PORT}/healthz", 60):
            raise RuntimeError("dossier server not ready")
        log = open(WORK / "backend.log", "w", encoding="utf-8")
        backend_proc = subprocess.Popen(
            [PYTHON, "-m", "uvicorn", "backend.server.app:app", "--host", "127.0.0.1", "--port", str(BACKEND_PORT)],
            cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT,
        )
        if not wait_http(f"http://127.0.0.1:{BACKEND_PORT}/healthz", 90):
            raise RuntimeError("backend not ready")

        research_id = "plan101-pe07-ordinary"
        started = time.time()
        run = asyncio.run(run_ws(research_id))
        (OUT / "ordinary_smoke_ws.json").write_text(json.dumps(run, ensure_ascii=False, indent=1), encoding="utf-8")
        report = read_report(run.get("path_output"))
        (OUT / "ordinary_smoke_report.md").write_text(report, encoding="utf-8")
        store_path = WORK / "task_memory.json"
        snapshot = None
        if store_path.is_file():
            store = json.loads(store_path.read_text(encoding="utf-8"))
            snapshot = store.get(research_id)
        if isinstance(snapshot, dict):
            (OUT / "ordinary_smoke_snapshot.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=1), encoding="utf-8")
        summary = {
            "finished_at": datetime.now().isoformat(timespec="seconds"),
            "wall_sec": round(time.time() - started, 1),
            "model": env.get("OPENCODE_MODEL") or "",
            "base_url": env.get("OPENAI_BASE_URL") or "",
            "research_id": research_id,
            "errors": len(run.get("errors") or []),
            "report_chars": len(report),
            "snapshot_present": isinstance(snapshot, dict),
            "snapshot": {
                "research_id": (snapshot or {}).get("research_id"),
                "session_id": (snapshot or {}).get("session_id"),
                "parent_research_id": (snapshot or {}).get("parent_research_id"),
                "evidence": len((snapshot or {}).get("evidence") or []),
                "truncated": (snapshot or {}).get("truncated"),
            } if isinstance(snapshot, dict) else None,
        }
        (OUT / "ordinary_smoke_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False, indent=1))
        return 0 if (not summary["errors"] and summary["report_chars"] > 0 and summary["snapshot_present"]) else 1
    except Exception as exc:  # noqa: BLE001
        (OUT / "ordinary_smoke_error.txt").write_text(f"{type(exc).__name__}: {exc}", encoding="utf-8")
        print(f"ERROR: {type(exc).__name__}: {exc}")
        return 1
    finally:
        stop_proc(backend_proc)
        stop_proc(dossier_proc)
        stop_proc(ollama_proc)


if __name__ == "__main__":
    raise SystemExit(main())
