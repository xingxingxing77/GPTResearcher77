# -*- coding: utf-8 -*-
"""计划 118：直接调用多智能体入口，核对真实模型结果的 costs 与 timeline.json。

验收工装：使用与 p143_c 相同的固定放行事实核查 stub，不改产品代码。
父进程启动资料袋与 Ollama，子进程跑一轮多智能体研究并返回 state（含 costs）。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
WORK = HERE / "work_direct"
PYTHON = os.environ.get("GPTR_VENV_PYTHON", "E:/GPT Researcher/.venv/Scripts/python.exe")
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5r2" / "frozen"
OLLAMA_EXE = Path("C:/Users/LUBIYUE/AppData/Local/Programs/Ollama/ollama.exe")
DOSSIER_PORT = 8790

EXPECTATIONS = json.loads((HERE / "expectations.json").read_text(encoding="utf-8"))
TASK = EXPECTATIONS["task"]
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
                        "x-opencode-session": "gpt-researcher-plan118-direct",
                        "User-Agent": "gpt-researcher/plan118",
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
            "MULTI_AGENTS_TASK_PATH": str(WORK / "multi_agents_task.json"),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
        }
    )
    return env


def prepare_task_config() -> None:
    source = ROOT / "multi_agents" / "task.json"
    task = json.loads(source.read_text(encoding="utf-8"))
    task["max_sections"] = int(TASK["multi_agents"]["max_sections"])
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / "multi_agents_task.json").write_text(
        json.dumps(task, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _stub_env(env: dict[str, str]) -> dict[str, str]:
    stub_env = dict(env)
    stub_dir = str(HERE / "stub_site")
    old_path = stub_env.get("PYTHONPATH") or ""
    stub_env["PYTHONPATH"] = stub_dir + (os.pathsep + old_path if old_path else "")
    stub_env["PLAN99_STUB_ROOT"] = str(ROOT)
    stub_env["PLAN99_STUB_FORCE_FACT_ACCEPT"] = "1"
    stub_env["PLAN99_STUB_MARKER"] = str(HERE / "stub_marker_direct.jsonl")
    return stub_env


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


def ensure_ollama(env: dict[str, str]):
    if wait_http("http://127.0.0.1:11434/api/tags", 3):
        return None
    WORK.mkdir(parents=True, exist_ok=True)
    log = open(WORK / "ollama_serve.log", "w", encoding="utf-8")
    proc = subprocess.Popen([str(OLLAMA_EXE), "serve"], cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT)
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
            str(HERE / "p143_b_dossier_server.py"),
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


async def worker_main(args: dict[str, Any]) -> int:
    sys.path.insert(0, str(ROOT))
    from multi_agents.main import run_research_task
    from gpt_researcher.utils.enum import Tone

    started = time.time()
    out_path = Path(args["out"])
    try:
        state = await run_research_task(
            TASK["turn1_query"],
            websocket=None,
            stream_output=None,
            tone=Tone.Objective,
            headers=None,
            research_id="plan118-direct-costs",
        )
        if not isinstance(state, dict):
            raise RuntimeError(f"state is not a dict: {type(state).__name__}")
        result = {
            "ok": True,
            "wall_sec": round(time.time() - started, 1),
            "model": os.environ.get("OPENCODE_MODEL") or "",
            "base_url": os.environ.get("OPENAI_BASE_URL") or "",
            "task_id": TASK_ID,
            "report_chars": len(str(state.get("report") or "")),
            "has_costs": "costs" in state,
            "costs": state.get("costs"),
            "failure": state.get("failure"),
            "task_memory_keys": sorted((state.get("task_memory") or {}).keys())
            if isinstance(state.get("task_memory"), dict)
            else None,
            "state_keys": sorted(state.keys()),
        }
        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0 if result["report_chars"] > 0 and result["has_costs"] else 1
    except Exception as exc:  # noqa: BLE001
        result = {
            "ok": False,
            "wall_sec": round(time.time() - started, 1),
            "error": f"{type(exc).__name__}: {exc}",
        }
        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--args-file", default="")
    args = parser.parse_args()
    if args.worker:
        payload = json.loads(Path(args.args_file).read_text(encoding="utf-8"))
        return asyncio.run(worker_main(payload))

    WORK.mkdir(parents=True, exist_ok=True)
    prepare_task_config()
    env = _load_env()
    run_env = build_env()
    ollama_proc = None
    dossier_proc = None
    started = time.time()
    try:
        ollama_proc = ensure_ollama(env)
        dossier_proc = start_dossier(env)
        outputs_dir = ROOT / "outputs"
        before = {p.name for p in outputs_dir.glob("run_*") if p.is_dir()}
        worker_args = WORK / "worker_args.json"
        worker_args.write_text(
            json.dumps({"out": str(HERE / "direct_e2e_summary.json")}, ensure_ascii=False),
            encoding="utf-8",
        )
        log_path = HERE / "direct_e2e_stdout.txt"
        with open(log_path, "w", encoding="utf-8") as log:
            proc = subprocess.run(
                [PYTHON, str(Path(__file__).resolve()), "--worker", "--args-file", str(worker_args)],
                cwd=str(ROOT),
                env=_stub_env(run_env),
                stdout=log,
                stderr=subprocess.STDOUT,
                timeout=2400,
            )
        after = {p.name for p in outputs_dir.glob("run_*") if p.is_dir()}
        new_dirs = sorted(after - before)
        copied = []
        out_archive = HERE / "direct_outputs"
        for name in new_dirs:
            src = outputs_dir / name
            timeline = src / "timeline.json"
            if timeline.is_file():
                dst = out_archive / name
                dst.mkdir(parents=True, exist_ok=True)
                shutil.copy2(timeline, dst / "timeline.json")
                copied.append({"dir": name, "timeline": str(dst / "timeline.json")})
        (HERE / "direct_output_dirs.json").write_text(
            json.dumps({"new_dirs": new_dirs, "copied": copied, "exit": proc.returncode}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        print(json.dumps({"exit": proc.returncode, "new_dirs": new_dirs, "wall_sec": round(time.time() - started, 1)}, ensure_ascii=False))
        return proc.returncode
    finally:
        stop_proc(dossier_proc)
        stop_proc(ollama_proc)


if __name__ == "__main__":
    raise SystemExit(main())
