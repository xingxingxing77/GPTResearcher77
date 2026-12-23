# -*- coding: utf-8 -*-
"""计划 112 任务 5 追问回归工装：进程、请求、日志与计数（不改产品；复制自 plan103 工装并改端口/路径）。"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values

SCRIPT_DIR = Path(__file__).resolve().parent
HERE = SCRIPT_DIR.parent
ROOT = HERE.parents[2]
PYTHON = os.environ.get("GPTR_VENV_PYTHON", "E:/GPT Researcher/.venv/Scripts/python.exe")
BACKEND_PORT = 8102
DOSSIER_PORT = 8792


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
                        "x-opencode-session": "gpt-researcher-plan112",
                        "User-Agent": "gpt-researcher/plan112",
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
        time.sleep(0.5)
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


def chat_once(
    report: str,
    question: str,
    research_id: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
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
            payload = {"raw_text": response.text[:4000]}
        return {
            "status_code": response.status_code,
            "latency_sec": elapsed,
            "research_id_sent": research_id,
            "session_id_sent": session_id,
            "request_body": body,
            "response": payload,
            "question": question,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "status_code": None,
            "latency_sec": round(time.time() - started, 2),
            "research_id_sent": research_id,
            "session_id_sent": session_id,
            "request_body": body,
            "error": f"{type(exc).__name__}: {exc}",
            "question": question,
        }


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


def count_http_calls_in_text(text: str) -> int:
    return len(re.findall(r"chat/completions", text))


def _read_from_offset(path: Path, offset: int) -> tuple[str, int]:
    if not path.is_file():
        return "", offset
    with open(path, "rb") as fh:
        fh.seek(offset)
        data = fh.read()
        new_offset = fh.tell()
    return data.decode("utf-8", errors="replace"), new_offset


def count_search_marker(path: Path, offset: int) -> tuple[int, int]:
    """返回 (实际搜索调用增量, 新偏移)。marker 里 patch=='TavilyClient.search' 且 detail!='patched' 才算一次搜索。"""
    text, new_offset = _read_from_offset(path, offset)
    calls = 0
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        if item.get("patch") == "TavilyClient.search" and item.get("detail") != "patched":
            calls += 1
    return calls, new_offset


def file_sha256(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()
