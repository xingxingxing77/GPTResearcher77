# -*- coding: utf-8 -*-
"""plan/99 阶段二：后端直接多智能体路径端到端验收（真实模型，先不跑）。

流程：启动资料袋(8790)与后端(8100) → WebSocket 跑 1 轮多智能体报告（max_sections=1）
→ 读取任务记忆快照并检查字段/上限 → /api/chat 追问引用证据摘句 → 同会话继续研究
1 轮（带 session_id/parent_research_id）→ 检查跨轮复用开启且跳过检索。
原始请求、响应、快照与耗时写到本目录和 work/。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import websockets
from dotenv import dotenv_values

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PYTHON = os.environ.get("GPTR_VENV_PYTHON", "E:/GPT Researcher/.venv/Scripts/python.exe")
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5r2" / "frozen"
OLLAMA_EXE = Path("C:/Users/LUBIYUE/AppData/Local/Programs/Ollama/ollama.exe")
BACKEND_PORT = 8100
DOSSIER_PORT = 8790

EXPECTATIONS = json.loads((HERE / "expectations.json").read_text(encoding="utf-8"))
TASK_NAME = (os.environ.get("PLAN101_TASK") or "").strip()
if not TASK_NAME:
    for _i, _arg in enumerate(sys.argv[1:]):
        if _arg == "--task" and _i + 2 <= len(sys.argv) - 1:
            TASK_NAME = sys.argv[_i + 2]
            break
TASK_NAME = TASK_NAME or EXPECTATIONS.get("default_task") or "PE07"
TASK = EXPECTATIONS["tasks"][TASK_NAME]
TASK_ID = TASK["task_id"]
OUT = HERE / TASK_ID
WORK = OUT / "work"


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
                        "x-opencode-session": "gpt-researcher-plan99-backend",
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
            "MULTI_AGENTS_TASK_PATH": str(WORK / "multi_agents_task.json"),
            "WORKING_MEMORY_TASK_MEMORY": "true",
            "WORKING_MEMORY_SESSION_REUSE": "true",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
        }
    )
    return env


def prepare_task_config() -> None:
    source = ROOT / "multi_agents" / "task.json"
    task = json.loads(source.read_text(encoding="utf-8"))
    task["max_sections"] = int(TASK["multi_agents"]["max_sections"])
    (WORK / "multi_agents_task.json").write_text(
        json.dumps(task, ensure_ascii=False, indent=2), encoding="utf-8"
    )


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


def ensure_ollama(env: dict[str, str]):
    if wait_http("http://127.0.0.1:11434/api/tags", 3):
        return None
    log = open(WORK / "ollama_serve.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [str(OLLAMA_EXE), "serve"],
        cwd=str(ROOT),
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    if not wait_http("http://127.0.0.1:11434/api/tags", 120):
        stop_proc(proc)
        raise RuntimeError("ollama not ready")
    return proc


def start_dossier(env: dict[str, str]):
    (WORK / "dossier").mkdir(parents=True, exist_ok=True)
    log = open(WORK / "dossier_server.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [
            PYTHON,
            str(HERE / "p150_b_dossier_server.py"),
            "--frozen",
            str(FROZEN),
            "--work",
            str(WORK / "dossier"),
            "--port",
            str(DOSSIER_PORT),
        ],
        cwd=str(ROOT),
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    if not wait_http(f"http://127.0.0.1:{DOSSIER_PORT}/healthz", 60):
        stop_proc(proc)
        raise RuntimeError("dossier server not ready")
    return proc


def start_backend(env: dict[str, str]):
    log = open(WORK / "backend.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [
            PYTHON,
            "-m",
            "uvicorn",
            "backend.server.app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(BACKEND_PORT),
        ],
        cwd=str(ROOT),
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    if not wait_http(f"http://127.0.0.1:{BACKEND_PORT}/healthz", 90):
        stop_proc(proc)
        raise RuntimeError("backend not ready")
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
    except Exception:  # noqa: BLE001
        pass


async def run_report_ws(
    task_query: str,
    research_id: str,
    session_id: str,
    parent_research_id: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "task": task_query,
        "report_type": "multi_agents",
        "report_source": "web",
        "tone": "Objective",
        "research_id": research_id,
        "session_id": session_id,
    }
    if parent_research_id:
        payload["parent_research_id"] = parent_research_id
    url = f"ws://127.0.0.1:{BACKEND_PORT}/ws"
    started = time.time()
    event_counts: dict[str, int] = {}
    errors: list[dict] = []
    path_output = None
    started_at = datetime.now().isoformat(timespec="seconds")
    async with websockets.connect(url, max_size=None, open_timeout=30) as ws:
        await ws.send("start " + json.dumps(payload, ensure_ascii=False))
        deadline = time.time() + 2400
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
        "started_at": started_at,
    }


def read_report_from_path(path_output: dict | None) -> str:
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


def chat_once(report: str, question: str, research_id: str | None = None, session_id: str | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {
        "report": report,
        "messages": [{"role": "user", "content": question}],
    }
    if research_id:
        body["research_id"] = research_id
    if session_id:
        body["session_id"] = session_id
    started = time.time()
    try:
        response = httpx.post(
            f"http://127.0.0.1:{BACKEND_PORT}/api/chat",
            json=body,
            timeout=300,
            trust_env=False,
        )
        elapsed = round(time.time() - started, 2)
        try:
            payload = response.json()
        except Exception:  # noqa: BLE001
            payload = {"raw_text": response.text[:2000]}
        return {
            "status_code": response.status_code,
            "latency_sec": elapsed,
            "research_id_sent": research_id,
            "session_id_sent": session_id,
            "question": question,
            "response": payload,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "status_code": None,
            "latency_sec": round(time.time() - started, 2),
            "research_id_sent": research_id,
            "session_id_sent": session_id,
            "question": question,
            "error": f"{type(exc).__name__}: {exc}",
        }


def read_snapshot(research_id: str) -> dict | None:
    store_path = WORK / "task_memory.json"
    if not store_path.is_file():
        return None
    data = json.loads(store_path.read_text(encoding="utf-8"))
    snapshot = data.get(research_id)
    return snapshot if isinstance(snapshot, dict) else None


def snapshot_stats(snapshot: dict | None) -> dict[str, Any] | None:
    if not isinstance(snapshot, dict):
        return None
    evidence = [item for item in (snapshot.get("evidence") or []) if isinstance(item, dict)]
    reuse_evidence = [
        item for item in (snapshot.get("reuse_evidence") or []) if isinstance(item, dict)
    ]
    citation_ids = [item.get("citation_id") for item in evidence]
    return {
        "bytes": len(json.dumps(snapshot, ensure_ascii=False).encode("utf-8")),
        "research_id": snapshot.get("research_id"),
        "session_id": snapshot.get("session_id"),
        "parent_research_id": snapshot.get("parent_research_id"),
        "evidence": len(evidence),
        "citation_ids": citation_ids,
        "citations_continuous": citation_ids == list(range(1, len(evidence) + 1)),
        "reuse_evidence": len(reuse_evidence),
        "reuse_max_text": max((len(str(item.get("text") or "")) for item in reuse_evidence), default=0),
        "reuse": snapshot.get("reuse"),
        "sub_queries": len(snapshot.get("sub_queries") or []),
        "facets": len(snapshot.get("facets") or []),
        "truncated": snapshot.get("truncated"),
    }


def _backend_log_text() -> str:
    path = WORK / "backend.log"
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def _count_http_calls() -> int:
    return len(re.findall(r"HTTP Request: POST https://opencode\.ai/zen/go/v1/chat/completions", _backend_log_text()))


def _count_log(needle: str) -> int:
    return sum(1 for line in _backend_log_text().splitlines() if needle in line)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    prepare_task_config()
    env = _load_env()
    backend_env = build_env()
    ollama_proc = None
    dossier_proc = None
    backend_proc = None
    started = time.time()
    try:
        ollama_proc = ensure_ollama(env)
        dossier_proc = start_dossier(env)
        backend_proc = start_backend(backend_env)
        health = {
            "date": datetime.now().date().isoformat(),
            "ollama": wait_http("http://127.0.0.1:11434/api/tags", 5),
            "dossier": wait_http(f"http://127.0.0.1:{DOSSIER_PORT}/healthz", 5),
            "backend": wait_http(f"http://127.0.0.1:{BACKEND_PORT}/healthz", 5),
            "model": backend_env.get("OPENCODE_MODEL") or "",
            "base_url": backend_env.get("OPENAI_BASE_URL") or "",
        }
        (OUT / "health_plan99_backend.json").write_text(
            json.dumps(health, ensure_ascii=False, indent=1), encoding="utf-8"
        )

        t1_id = f"plan101-{TASK_ID.lower()}-t1"
        t2_id = f"plan101-{TASK_ID.lower()}-t2"
        t1_session = t1_id

        turn1 = asyncio.run(run_report_ws(TASK["turn1_query"], t1_id, t1_session))
        (OUT / "backend_turn1_ws.json").write_text(
            json.dumps(turn1, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        report1 = read_report_from_path(turn1.get("path_output"))
        (OUT / "backend_turn1_report.md").write_text(report1, encoding="utf-8")
        snapshot1 = read_snapshot(t1_id)
        if snapshot1 is not None:
            (OUT / "backend_turn1_snapshot.json").write_text(
                json.dumps(snapshot1, ensure_ascii=False, indent=1), encoding="utf-8"
            )
        if turn1.get("errors") or not report1 or snapshot1 is None:
            raise RuntimeError(
                f"turn1 failed: errors={len(turn1.get('errors') or [])} report_chars={len(report1)} snapshot={snapshot1 is not None}"
            )


        followup = chat_once(
            report1,
            TASK["followup_evidence_question"],
            research_id=t1_id,
            session_id=t1_session,
        )
        (OUT / "backend_followup.json").write_text(
            json.dumps(followup, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        control = chat_once(report1, TASK["ordinary_chat_question"])
        (OUT / "backend_chat_control_no_id.json").write_text(
            json.dumps(control, ensure_ascii=False, indent=1), encoding="utf-8"
        )

        turn2 = asyncio.run(
            run_report_ws(
                TASK["turn2_query"],
                t2_id,
                t1_session,
                parent_research_id=t1_id,
            )
        )
        (OUT / "backend_turn2_ws.json").write_text(
            json.dumps(turn2, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        report2 = read_report_from_path(turn2.get("path_output"))
        (OUT / "backend_turn2_report.md").write_text(report2, encoding="utf-8")
        snapshot2 = read_snapshot(t2_id)
        if snapshot2 is not None:
            (OUT / "backend_turn2_snapshot.json").write_text(
                json.dumps(snapshot2, ensure_ascii=False, indent=1), encoding="utf-8"
            )

        summary = {
            "finished_at": datetime.now().isoformat(timespec="seconds"),
            "wall_sec": round(time.time() - started, 1),
            "model": backend_env.get("OPENCODE_MODEL") or "",
            "base_url": backend_env.get("OPENAI_BASE_URL") or "",
            "task_id": TASK_ID,
            "max_sections": TASK["multi_agents"]["max_sections"],
            "fact_check_revision_count_from_log": _count_log("事实核查发现问题"),
            "fact_check_pass_count_from_log": _count_log("草稿已通过事实核查"),
            "fact_check_rounds_from_log": _count_log("正在核查汇总草稿中的事实"),
            "model_calls": _count_http_calls(),
            "turn1": {
                "wall_sec": turn1.get("wall_sec"),
                "errors": len(turn1.get("errors") or []),
                "report_chars": len(report1),
                "snapshot": snapshot_stats(snapshot1),
            },
            "followup": {
                "status_code": followup.get("status_code"),
                "latency_sec": followup.get("latency_sec"),
                "metadata": (((followup.get("response") or {}).get("response") or {}).get("metadata")),
            },
            "control": {
                "status_code": control.get("status_code"),
                "metadata": (((control.get("response") or {}).get("response") or {}).get("metadata")),
            },
            "turn2": {
                "wall_sec": turn2.get("wall_sec"),
                "errors": len(turn2.get("errors") or []),
                "report_chars": len(report2),
                "snapshot": snapshot_stats(snapshot2),
            },
        }
        (OUT / "backend_e2e_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        print(json.dumps(summary, ensure_ascii=False, indent=1))
        return 0
    except Exception as exc:  # noqa: BLE001
        (OUT / "backend_e2e_error.txt").write_text(
            f"{type(exc).__name__}: {exc}", encoding="utf-8"
        )
        print(f"ERROR: {type(exc).__name__}: {exc}")
        return 1
    finally:
        stop_proc(backend_proc)
        stop_proc(dossier_proc)
        stop_proc(ollama_proc)


if __name__ == "__main__":
    raise SystemExit(main())
