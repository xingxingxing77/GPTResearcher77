# -*- coding: utf-8 -*-
"""统一验收工装公共函数：环境、资料袋服务、单题子进程运行、错误补跑。"""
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

SCRIPTS = Path(__file__).resolve().parent


def find_root(start: Path) -> Path:
    for parent in start.resolve().parents:
        if (parent / "gpt_researcher").is_dir() and (parent / "outputs").is_dir():
            return parent
    raise RuntimeError(f"cannot find repo root from {start}")


ROOT = find_root(SCRIPTS)
PYTHON = os.environ.get("GPTR_VENV_PYTHON", "E:/GPT Researcher/.venv/Scripts/python.exe")
OLLAMA_EXE = Path("C:/Users/LUBIYUE/AppData/Local/Programs/Ollama/ollama.exe")
DOSSIER_PORT = 8790

BASE_FLAGS = {
    "WORKING_MEMORY_LEDGER": "true",
    "WORKING_MEMORY_RETRY": "true",
    "WORKING_MEMORY_QUERY_VARIANTS": "true",
    "WORKING_MEMORY_PLAN_COVERAGE": "true",
    "WORKING_MEMORY_ANSWER_COVERAGE": "true",
    "WORKING_MEMORY_DECLARATION_GATE": "false",
    "WORKING_MEMORY_LEDGER_SEMANTIC": "true",
    "WORKING_MEMORY_WEAK_EVIDENCE": "true",
    "WORKING_MEMORY_LLM_REWRITE": "true",
    "MAX_ITERATIONS": "3",
    "CURATE_SOURCES": "false",
}


def load_env() -> dict[str, str]:
    values = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}
    env = os.environ.copy()
    for key in list(env):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            env.pop(key, None)
    env.update(values)
    return env


def build_env(extra: dict[str, Any] | None = None, dossier_port: int = DOSSIER_PORT, task_id: str = "") -> dict[str, str]:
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
                        "x-opencode-session": "gpt-researcher-unified-verification",
                        "User-Agent": "gpt-researcher/unified-verification",
                    },
                },
                ensure_ascii=False,
            ),
            "EMBEDDING": "ollama:bge-m3",
            "RETRIEVER": "custom",
            "RETRIEVER_ENDPOINT": f"http://127.0.0.1:{dossier_port}/search",
            "RETRIEVER_ARG_TASK": task_id,
            "MEMORY_ENABLED": "false",
            "TAVILY_API_KEY": "",
            "NO_PROXY": "localhost,127.0.0.1,::1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
        }
    )
    for key, value in BASE_FLAGS.items():
        env[key] = str(value)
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
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=20)
        else:
            proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    except Exception:  # noqa: BLE001
        pass


def ensure_ollama(env: dict[str, str], work: Path):
    if wait_http("http://127.0.0.1:11434/api/tags", 3):
        return None
    work.mkdir(parents=True, exist_ok=True)
    log = open(work / "ollama_serve.log", "w", encoding="utf-8")
    proc = subprocess.Popen([str(OLLAMA_EXE), "serve"], cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT)
    if not wait_http("http://127.0.0.1:11434/api/tags", 120):
        stop_proc(proc)
        raise RuntimeError("ollama not ready")
    return proc


def start_dossier(
    env: dict[str, str],
    work: Path,
    frozen: Path,
    port: int,
    server_name: str = "exam_server.py",
):
    (work / "dossier").mkdir(parents=True, exist_ok=True)
    log = open(work / "dossier_server.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [
            PYTHON,
            str(SCRIPTS / server_name),
            "--frozen",
            str(frozen),
            "--work",
            str(work / "dossier"),
            "--port",
            str(port),
        ],
        cwd=str(ROOT),
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    if not wait_http(f"http://127.0.0.1:{port}/healthz", 60):
        stop_proc(proc)
        raise RuntimeError("dossier server not ready")
    return proc


def _is_bad_result(result: dict[str, Any]) -> bool:
    if not result.get("ok"):
        return True
    if int(result.get("report_chars") or 0) <= 0:
        return True
    return False


def run_job(
    job: dict[str, Any],
    *,
    out_path: Path,
    work_root: Path,
    frozen: Path,
    dossier_port: int,
    timeout_s: int = 1500,
) -> dict[str, Any]:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    attempt_paths: list[str] = []
    last_result: dict[str, Any] = {}
    for attempt in (1, 2):
        args = {
            "case_id": f"{job['config'] or job.get('group') or 'default'}-{job['qid']}-p{job['run']}-a{attempt}",
            "qid": job["qid"],
            "run": job["run"],
            "config": job.get("config"),
            "group": job.get("group") or "default",
            "query": job["query"],
            "out": str(out_path),
        }
        args_file = work_root / "jobs" / f"{args['case_id']}.json"
        args_file.parent.mkdir(parents=True, exist_ok=True)
        args_file.write_text(json.dumps(args, ensure_ascii=False), encoding="utf-8")
        env = build_env(job.get("env_flags") or {}, dossier_port=dossier_port, task_id=job["qid"])
        log_path = work_root / "logs" / f"{args['case_id']}.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        started = time.time()
        with open(log_path, "w", encoding="utf-8") as log:
            try:
                proc = subprocess.run(
                    [PYTHON, str(SCRIPTS / "run_case_worker.py"), str(args_file)],
                    cwd=str(ROOT),
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    timeout=timeout_s,
                )
                exit_code = proc.returncode
                error = ""
            except subprocess.TimeoutExpired:
                exit_code = 124
                error = f"timeout after {timeout_s}s"
        try:
            result = json.loads(out_path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            result = {"ok": False, "error": f"result unreadable: {type(exc).__name__}: {exc}"}
        result["_attempt"] = attempt
        result["_exit_code"] = exit_code
        result["_subprocess_wall_sec"] = round(time.time() - started, 1)
        if error:
            result["_error"] = error
        result["_log"] = str(log_path)
        attempt_paths.append(str(out_path))
        last_result = result
        if not _is_bad_result(result):
            break
        # 保留第一次结果，第二次写回同一路径前另存
        if attempt == 1:
            backup = out_path.with_name(out_path.stem + ".attempt1.json")
            backup.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    last_result["_attempts"] = len(attempt_paths)
    last_result["_attempt_paths"] = attempt_paths
    out_path.write_text(json.dumps(last_result, ensure_ascii=False), encoding="utf-8")
    return last_result
