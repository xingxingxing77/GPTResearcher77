# -*- coding: utf-8 -*-
"""plan/99 阶段二：LangGraph 独立服务路径端到端验收（真实模型，先不跑）。

流程：启动资料袋(8790)、后端(8100)、本机 LangGraph 服务(2024) →
第 1 轮：取复用载荷（应为空）→ 图输入带 research_id/session_id → 跑图 →
提交最终状态中的任务记忆快照到后端 → 检查可按研究编号读到 → /api/chat 追问 →
第 2 轮同会话继续：带 session_id/parent_research_id 取复用载荷并放入图输入 →
跑图 → 提交快照 → 检查报告记录带会话字段。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PYTHON = os.environ.get("GPTR_VENV_PYTHON", "E:/GPT Researcher/.venv/Scripts/python.exe")
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5r2" / "frozen"
OLLAMA_EXE = Path("C:/Users/LUBIYUE/AppData/Local/Programs/Ollama/ollama.exe")
BACKEND_PORT = 8100
DOSSIER_PORT = 8790
LANGGRAPH_PORT = 2024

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
                        "x-opencode-session": "gpt-researcher-plan99-langgraph",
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


def wait_langgraph(timeout_s: int) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        for path in ("/ok", "/docs"):
            try:
                response = httpx.get(f"http://127.0.0.1:{LANGGRAPH_PORT}{path}", timeout=3, trust_env=False)
                if response.status_code == 200:
                    return True
            except Exception:  # noqa: BLE001
                pass
        try:
            response = httpx.post(
                f"http://127.0.0.1:{LANGGRAPH_PORT}/assistants/search",
                json={"offset": 0, "limit": 10},
                timeout=3,
                trust_env=False,
            )
            if response.status_code == 200:
                return True
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1.5)
    return False


def find_langgraph_cli() -> str:
    # 优先级：LANGGRAPH_CLI 环境变量 → 工作树隔离 venv（.venv-langgraph）→ 主 venv / PATH
    candidates: list[Path] = []
    override = os.environ.get("LANGGRAPH_CLI", "").strip()
    if override:
        candidates.append(Path(override))
    isolated = ROOT / ".venv-langgraph" / "Scripts"
    candidates.extend(
        [
            isolated / "langgraph.exe",
            isolated / "langgraph",
            isolated / "langgraph.cmd",
        ]
    )
    venv_dir = Path(PYTHON).resolve().parent
    candidates.extend(
        [
            venv_dir / "langgraph.exe",
            venv_dir / "langgraph",
            venv_dir / "langgraph.cmd",
            ROOT / ".venv" / "Scripts" / "langgraph.exe",
            ROOT / ".venv" / "Scripts" / "langgraph",
        ]
    )
    for path in candidates:
        if path.is_file():
            return str(path)
    which = shutil.which("langgraph")
    if which:
        return which
    raise RuntimeError(
        "未找到 langgraph CLI（主 venv 与 PATH 均无）；阶段二需先确认 langgraph-cli 可用"
    )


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
    log = open(WORK / "backend_langgraph.log", "w", encoding="utf-8")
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


def prepare_langgraph_config(env: dict[str, str]) -> Path:
    """验收工装：生成临时 LangGraph 配置与模型环境文件，避免仓库 .env 覆盖验收模型。"""
    OUT.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    env_path = WORK / "langgraph_env.env"
    lines: list[str] = []
    for key, value in env.items():
        if key in {"PYTHONPATH", "PLAN99_STUB_ROOT", "PLAN99_STUB_FORCE_FACT_ACCEPT", "PLAN99_STUB_MARKER"}:
            continue
        lines.append(f"{key}={str(value).replace(chr(13), '').replace(chr(10), ' ')}")
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    # 配置必须放在仓库根（相对路径与本仓库根 langgraph.json 一致； 路径以 ./ 开头）
    config = {
        "python_version": "3.11",
        "dependencies": ["./multi_agents"],
        "graphs": {"agent": "./multi_agents/agent.py:graph"},
        "env": str(env_path),
    }
    config_path = ROOT / ".plan101_acceptance_langgraph.json"
    config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    return config_path


def start_langgraph(cli_path: str, env: dict[str, str]):
    config_path = prepare_langgraph_config(env)
    log = open(WORK / "langgraph_dev.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [
            cli_path,
            "dev",
            "--no-browser",
            "--host",
            "127.0.0.1",
            "--port",
            str(LANGGRAPH_PORT),
            "--config",
            str(config_path),
        ],
        cwd=str(ROOT),
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    if not wait_langgraph(120):
        stop_proc(proc)
        raise RuntimeError("langgraph dev not ready")
    return proc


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

def _backend_get(path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    response = httpx.get(
        f"http://127.0.0.1:{BACKEND_PORT}{path}",
        params=params,
        timeout=60,
        trust_env=False,
    )
    return {
        "status_code": response.status_code,
        "body": response.json() if response.headers.get("content-type", "").startswith("application/json") else response.text[:2000],
    }


def _backend_post(path: str, body: dict[str, Any]) -> dict[str, Any]:
    response = httpx.post(
        f"http://127.0.0.1:{BACKEND_PORT}{path}",
        json=body,
        timeout=120,
        trust_env=False,
    )
    return {
        "status_code": response.status_code,
        "body": response.json() if response.headers.get("content-type", "").startswith("application/json") else response.text[:2000],
    }


def build_graph_input(
    query: str,
    research_id: str,
    session_id: str,
    model: str,
    parent_research_id: str | None = None,
    reuse_payload: dict | None = None,
) -> dict[str, Any]:
    template = json.loads((ROOT / "multi_agents" / "task.json").read_text(encoding="utf-8"))
    task_fields: dict[str, Any] = dict(template)
    task_fields.update(
        {
            "query": query,
            "model": model,
            "max_sections": int(TASK["multi_agents"]["max_sections"]),
            "source": "web",
            "research_id": research_id,
            "session_id": session_id,
        }
    )
    if parent_research_id:
        task_fields["parent_research_id"] = parent_research_id
    if isinstance(reuse_payload, dict):
        task_fields["session_reuse"] = reuse_payload
    return {"task": task_fields}


def get_assistant_id() -> str:
    response = httpx.post(
        f"http://127.0.0.1:{LANGGRAPH_PORT}/assistants/search",
        json={"offset": 0, "limit": 10},
        timeout=30,
        trust_env=False,
    )
    response.raise_for_status()
    data = response.json()
    assistants = data.get("assistants") if isinstance(data, dict) else data
    if not assistants:
        raise RuntimeError("LangGraph 服务没有可用 assistant")
    return str(assistants[0]["assistant_id"])


def stream_graph_run(assistant_id: str, graph_input: dict[str, Any]) -> dict[str, Any]:
    thread_response = httpx.post(
        f"http://127.0.0.1:{LANGGRAPH_PORT}/threads",
        json={},
        timeout=30,
        trust_env=False,
    )
    thread_response.raise_for_status()
    thread_id = str(thread_response.json()["thread_id"])
    started = time.time()
    final_state: dict[str, Any] = {}
    event_count = 0
    with httpx.stream(
        "POST",
        f"http://127.0.0.1:{LANGGRAPH_PORT}/threads/{thread_id}/runs/stream",
        json={
            "assistant_id": assistant_id,
            "input": graph_input,
            "stream_mode": "values",
        },
        timeout=httpx.Timeout(2400, connect=30),
        trust_env=False,
    ) as response:
        response.raise_for_status()
        current_event = ""
        for raw_line in response.iter_lines():
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith("event:"):
                current_event = line.split(":", 1)[1].strip()
                continue
            if not line.startswith("data:"):
                continue
            payload_text = line[5:].strip()
            if not payload_text or payload_text == "[DONE]":
                continue
            try:
                payload = json.loads(payload_text)
            except Exception:  # noqa: BLE001
                continue
            if isinstance(payload, dict):
                event_count += 1
                if current_event == "values" or (not current_event and ("report" in payload or "task_memory" in payload)):
                    final_state = payload
        if not final_state or ("report" not in final_state and "task_memory" not in final_state):
            try:
                state_resp = httpx.get(
                    f"http://127.0.0.1:{LANGGRAPH_PORT}/threads/{thread_id}/state",
                    timeout=30,
                    trust_env=False,
                )
                if state_resp.status_code == 200:
                    state_body = state_resp.json()
                    values = state_body.get("values") if isinstance(state_body, dict) else None
                    if isinstance(values, dict):
                        final_state = values
            except Exception:  # noqa: BLE001
                pass
    return {
        "thread_id": thread_id,
        "wall_sec": round(time.time() - started, 1),
        "event_count": event_count,
        "final_state": final_state,
        "report": str(final_state.get("report") or ""),
        "task_memory": final_state.get("task_memory"),
    }


def _langgraph_log_text() -> str:
    path = WORK / "langgraph_dev.log"
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def _count_http_calls() -> int:
    return len(re.findall(r"HTTP Request: POST https://opencode\.ai/zen/go/v1/chat/completions", _langgraph_log_text()))


def _count_log(needle: str) -> int:
    return sum(1 for line in _langgraph_log_text().splitlines() if needle in line)


def main() -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    env = build_env()
    model = env.get("OPENCODE_MODEL") or "deepseek-v4.1-flash"
    ollama_proc = None
    dossier_proc = None
    backend_proc = None
    langgraph_proc = None
    started = time.time()
    try:
        cli_path = find_langgraph_cli()
        ollama_proc = ensure_ollama(env)
        dossier_proc = start_dossier(env)
        backend_proc = start_backend(env)
        langgraph_proc = start_langgraph(cli_path, env)
        assistant_id = get_assistant_id()
        health = {
            "date": datetime.now().date().isoformat(),
            "backend_port": BACKEND_PORT,
            "dossier_port": DOSSIER_PORT,
            "langgraph_port": LANGGRAPH_PORT,
            "langgraph_cli": cli_path,
            "assistant_id": assistant_id,
            "model": model,
            "base_url": env.get("OPENAI_BASE_URL") or "",
        }
        (OUT / "health_plan99_langgraph.json").write_text(
            json.dumps(health, ensure_ascii=False, indent=1), encoding="utf-8"
        )

        t1_id = "plan101-pe07-lg-t1"
        t2_id = "plan101-pe07-lg-t2"
        session_id = "plan101-pe07-lg-session"

        reuse_before = _backend_get(
            "/api/task-memory/reuse",
            {
                "session_id": session_id,
                "exclude_research_id": t1_id,
            },
        )
        (OUT / "langgraph_reuse_before_turn1.json").write_text(
            json.dumps(reuse_before, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        reuse_payload_t1 = (
            (reuse_before.get("body") or {}).get("reuse")
            if isinstance(reuse_before.get("body"), dict)
            else None
        )
        input1 = build_graph_input(
            TASK["turn1_query"],
            t1_id,
            session_id,
            model,
            reuse_payload=reuse_payload_t1 if isinstance(reuse_payload_t1, dict) else None,
        )
        (OUT / "langgraph_turn1_input.json").write_text(
            json.dumps(input1, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        run1 = stream_graph_run(assistant_id, input1)
        final_state1 = run1.pop("final_state", {})
        (OUT / "langgraph_turn1_final_state.json").write_text(
            json.dumps(final_state1, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        (OUT / "langgraph_turn1_run.json").write_text(
            json.dumps(run1, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        snapshot1 = run1.get("task_memory")
        submit1 = _backend_post(
            "/api/task-memory/snapshot",
            {
                "research_id": t1_id,
                "session_id": session_id,
                "snapshot": snapshot1,
            },
        )
        report_save1 = _backend_post(
            "/api/reports",
            {
                "id": t1_id,
                "question": TASK["turn1_query"],
                "answer": run1.get("report") or "",
                "orderedData": [],
                "chatMessages": [],
                "report_type": "multi_agents",
                "session_id": session_id,
            },
        )
        report_get1 = _backend_get(f"/api/reports/{t1_id}")
        followup1 = _backend_post(
            "/api/chat",
            {
                "report": run1.get("report") or "",
                "messages": [{"role": "user", "content": TASK["followup_evidence_question"]}],
                "research_id": t1_id,
                "session_id": session_id,
            },
        )
        for name, value in (
            ("langgraph_turn1_snapshot_submit.json", submit1),
            ("langgraph_turn1_report_save.json", report_save1),
            ("langgraph_turn1_report_get.json", report_get1),
            ("langgraph_turn1_followup.json", followup1),
        ):
            (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")

        reuse_turn2 = _backend_get(
            "/api/task-memory/reuse",
            {
                "session_id": session_id,
                "parent_research_id": t1_id,
                "exclude_research_id": t2_id,
            },
        )
        (OUT / "langgraph_reuse_turn2.json").write_text(
            json.dumps(reuse_turn2, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        reuse_payload_t2 = (
            (reuse_turn2.get("body") or {}).get("reuse")
            if isinstance(reuse_turn2.get("body"), dict)
            else None
        )
        input2 = build_graph_input(
            TASK["turn2_query"],
            t2_id,
            session_id,
            model,
            parent_research_id=t1_id,
            reuse_payload=reuse_payload_t2 if isinstance(reuse_payload_t2, dict) else None,
        )
        (OUT / "langgraph_turn2_input.json").write_text(
            json.dumps(input2, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        run2 = stream_graph_run(assistant_id, input2)
        final_state2 = run2.pop("final_state", {})
        (OUT / "langgraph_turn2_final_state.json").write_text(
            json.dumps(final_state2, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        (OUT / "langgraph_turn2_run.json").write_text(
            json.dumps(run2, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        snapshot2 = run2.get("task_memory")
        submit2 = _backend_post(
            "/api/task-memory/snapshot",
            {
                "research_id": t2_id,
                "session_id": session_id,
                "parent_research_id": t1_id,
                "snapshot": snapshot2,
            },
        )
        report_save2 = _backend_post(
            "/api/reports",
            {
                "id": t2_id,
                "question": TASK["turn2_query"],
                "answer": run2.get("report") or "",
                "orderedData": [],
                "chatMessages": [],
                "report_type": "multi_agents",
                "session_id": session_id,
                "parent_research_id": t1_id,
            },
        )
        report_get2 = _backend_get(f"/api/reports/{t2_id}")
        for name, value in (
            ("langgraph_turn2_snapshot_submit.json", submit2),
            ("langgraph_turn2_report_save.json", report_save2),
            ("langgraph_turn2_report_get.json", report_get2),
        ):
            (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")

        cross_session = _backend_get(
            "/api/task-memory/reuse",
            {
                "session_id": "plan99-other-session",
                "exclude_research_id": "plan99-other-research",
            },
        )
        (OUT / "langgraph_cross_session_reuse.json").write_text(
            json.dumps(cross_session, ensure_ascii=False, indent=1), encoding="utf-8"
        )

        summary = {
            "finished_at": datetime.now().isoformat(timespec="seconds"),
            "wall_sec": round(time.time() - started, 1),
            "model": model,
            "base_url": env.get("OPENAI_BASE_URL") or "",
            "task_id": TASK_ID,
            "fact_check_revision_count_from_log": _count_log("事实核查发现问题"),
            "fact_check_pass_count_from_log": _count_log("草稿已通过事实核查"),
            "fact_check_rounds_from_log": _count_log("正在核查汇总草稿中的事实"),
            "model_calls": _count_http_calls(),
            "session_id": session_id,
            "turn1": {
                "wall_sec": run1.get("wall_sec"),
                "event_count": run1.get("event_count"),
                "report_chars": len(run1.get("report") or ""),
                "snapshot_present": isinstance(snapshot1, dict),
                "snapshot": {
                    key: (snapshot1 or {}).get(key)
                    for key in ("research_id", "session_id", "parent_research_id", "truncated")
                }
                if isinstance(snapshot1, dict)
                else None,
                "reuse_before": reuse_before,
                "snapshot_submit": submit1,
                "report_get": report_get1,
                "followup": followup1,
            },
            "turn2": {
                "wall_sec": run2.get("wall_sec"),
                "event_count": run2.get("event_count"),
                "report_chars": len(run2.get("report") or ""),
                "snapshot_present": isinstance(snapshot2, dict),
                "snapshot": {
                    key: (snapshot2 or {}).get(key)
                    for key in ("research_id", "session_id", "parent_research_id", "reuse")
                }
                if isinstance(snapshot2, dict)
                else None,
                "reuse_turn2": reuse_turn2,
                "snapshot_submit": submit2,
                "report_get": report_get2,
            },
            "cross_session": cross_session,
        }
        (OUT / "langgraph_e2e_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        print(json.dumps(summary, ensure_ascii=False, indent=1))
        return 0
    except Exception as exc:  # noqa: BLE001
        (OUT / "langgraph_e2e_error.txt").write_text(
            f"{type(exc).__name__}: {exc}", encoding="utf-8"
        )
        print(f"ERROR: {type(exc).__name__}: {exc}")
        return 1
    finally:
        stop_proc(langgraph_proc)
        stop_proc(backend_proc)
        stop_proc(dossier_proc)
        stop_proc(ollama_proc)


if __name__ == "__main__":
    raise SystemExit(main())
