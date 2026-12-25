# -*- coding: utf-8 -*-
"""plan/103 稳定性验收公共工装：进程、请求、日志、快照与受控替身（不改产品）。"""
from __future__ import annotations

import asyncio
import json
import os
import re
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
PYTHON = os.environ.get("GPTR_VENV_PYTHON", "E:/GPT Researcher/.venv/Scripts/python.exe")
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5r2" / "frozen"
OLLAMA_EXE = Path("C:/Users/LUBIYUE/AppData/Local/Programs/Ollama/ollama.exe")
BACKEND_PORT = 8101
DOSSIER_PORT = 8791
WORK = HERE / "work"


def load_env() -> dict[str, str]:
    values = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}
    env = os.environ.copy()
    for key in list(env):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            env.pop(key, None)
    env.update(values)
    return env


def build_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    base = load_env()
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
                        "x-opencode-session": "gpt-researcher-plan103",
                        "User-Agent": "gpt-researcher/plan103",
                    },
                },
                ensure_ascii=False,
            ),
            "EMBEDDING": "ollama:bge-m3",
            "MEMORY_ENABLED": "false",
            "TAVILY_API_KEY": "",
            "NO_PROXY": "localhost,127.0.0.1,::1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
        }
    )
    if extra:
        env.update({str(k): str(v) for k, v in extra.items()})
    return env


def model_info(env: dict[str, str]) -> dict[str, str]:
    return {
        "model": (env.get("OPENCODE_MODEL") or "deepseek-v4.1-flash").strip(),
        "base_url": env.get("OPENAI_BASE_URL") or "",
        "date": datetime.now().date().isoformat(),
    }


def wait_http(url: str, timeout_s: int) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            response = httpx.get(url, timeout=3, trust_env=False)
            if response.status_code == 200:
                return True
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1.0)
    return False


def stop_proc(proc) -> None:
    if proc is None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True,
                timeout=20,
            )
        else:
            proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    except Exception:  # noqa: BLE001
        pass


def start_dossier(env: dict[str, str], work: Path):
    (work / "dossier").mkdir(parents=True, exist_ok=True)
    log = open(work / "dossier_server.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [
            PYTHON,
            str(HERE / "p153_dossier_server.py"),
            "--frozen",
            str(FROZEN),
            "--work",
            str(work / "dossier"),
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


def start_backend(env: dict[str, str], work: Path, log_name: str):
    work.mkdir(parents=True, exist_ok=True)
    log = open(work / log_name, "w", encoding="utf-8")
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


def prepare_task_config(work: Path) -> None:
    source = ROOT / "multi_agents" / "task.json"
    task = json.loads(source.read_text(encoding="utf-8"))
    task["max_sections"] = 1
    work.mkdir(parents=True, exist_ok=True)
    (work / "multi_agents_task.json").write_text(
        json.dumps(task, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def write_store(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def chat_messages(
    report: str,
    messages: list[dict[str, str]],
    research_id: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {"report": report, "messages": messages}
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
            payload = {"raw_text": response.text[:4000]}
        return {
            "status_code": response.status_code,
            "latency_sec": elapsed,
            "research_id_sent": research_id,
            "session_id_sent": session_id,
            "messages_sent": messages,
            "request_body": body,
            "response": payload,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "status_code": None,
            "latency_sec": round(time.time() - started, 2),
            "research_id_sent": research_id,
            "session_id_sent": session_id,
            "messages_sent": messages,
            "request_body": body,
            "error": f"{type(exc).__name__}: {exc}",
        }


def chat_once(
    report: str,
    question: str,
    research_id: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    call = chat_messages(
        report,
        [{"role": "user", "content": question}],
        research_id=research_id,
        session_id=session_id,
    )
    call["question"] = question
    return call


def chat_answer(call: dict[str, Any]) -> str:
    try:
        return str(call["response"]["response"]["content"])
    except Exception:  # noqa: BLE001
        return ""


def chat_metadata(call: dict[str, Any]) -> dict[str, Any]:
    try:
        meta = call["response"]["response"].get("metadata")
        return meta if isinstance(meta, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def chat_error(call: dict[str, Any]) -> str:
    try:
        response = call["response"]
        if isinstance(response, dict) and response.get("error"):
            return str(response["error"])
    except Exception:  # noqa: BLE001
        pass
    return str(call.get("error") or "")


def count_http_calls(log_path: Path) -> int:
    if not log_path.is_file():
        return 0
    text = log_path.read_text(encoding="utf-8", errors="replace")
    return len(re.findall(r"HTTP Request: POST https://opencode\.ai/zen/go/v1/chat/completions", text))


def count_log_line(log_path: Path, needle: str) -> int:
    if not log_path.is_file():
        return 0
    text = log_path.read_text(encoding="utf-8", errors="replace")
    return sum(1 for line in text.splitlines() if needle in line)


def file_sha256(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_result(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def load_input(task: str, name: str) -> str:
    return (HERE / "inputs" / task / name).read_text(encoding="utf-8")


def load_snapshot(task: str, name: str = "backend_turn1_snapshot.json") -> dict[str, Any]:
    return read_json(HERE / "inputs" / task / name)


def snapshot_store_entry(
    task: str,
    research_id: str,
    session_id: str,
    snapshot_name: str = "backend_turn1_snapshot.json",
) -> dict[str, Any]:
    snap = load_snapshot(task, snapshot_name)
    snap["research_id"] = research_id
    snap["session_id"] = session_id
    return snap


async def run_report_ws(
    task_query: str,
    research_id: str,
    session_id: str | None = None,
    parent_research_id: str | None = None,
    report_type: str = "research_report",
    timeout_s: int = 1800,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "task": task_query,
        "report_type": report_type,
        "report_source": "web",
        "tone": "Objective",
        "research_id": research_id,
    }
    if session_id:
        payload["session_id"] = session_id
    if parent_research_id:
        payload["parent_research_id"] = parent_research_id
    url = f"ws://127.0.0.1:{BACKEND_PORT}/ws"
    started = time.time()
    event_counts: dict[str, int] = {}
    errors: list[dict] = []
    path_output = None
    async with websockets.connect(url, max_size=None, open_timeout=30) as ws:
        await ws.send("start " + json.dumps(payload, ensure_ascii=False))
        deadline = time.time() + timeout_s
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


def ws_chat(report: str, messages: list[dict[str, str]], research_id: str | None = None, session_id: str | None = None) -> dict[str, Any]:
    async def _run() -> dict[str, Any]:
        payload: dict[str, Any] = {"report": report, "messages": messages}
        if research_id:
            payload["research_id"] = research_id
        if session_id:
            payload["session_id"] = session_id
        url = f"ws://127.0.0.1:{BACKEND_PORT}/ws"
        async with websockets.connect(url, max_size=None, open_timeout=30) as ws:
            await ws.send("chat " + json.dumps(payload, ensure_ascii=False))
            deadline = time.time() + 300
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
                    continue
                if data.get("type") == "chat":
                    return {"payload": payload, "response": data}
        return {"payload": payload, "response": None, "error": "ws_chat timeout"}

    return asyncio.run(_run())


def post_snapshot(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        response = httpx.post(
            f"http://127.0.0.1:{BACKEND_PORT}/api/task-memory/snapshot",
            json=payload,
            timeout=30,
            trust_env=False,
        )
        try:
            body = response.json()
        except Exception:  # noqa: BLE001
            body = {"raw_text": response.text[:1000]}
        return {"status_code": response.status_code, "body": body}
    except Exception as exc:  # noqa: BLE001
        return {"status_code": None, "error": f"{type(exc).__name__}: {exc}"}


def backend_health() -> bool:
    return wait_http(f"http://127.0.0.1:{BACKEND_PORT}/healthz", 5)
