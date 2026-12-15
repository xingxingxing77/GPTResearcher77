# -*- coding: utf-8 -*-
"""plan/94 多轮端到端验收：3 个单元 × 3 次查询，经真实后端 WebSocket 接口。

每个单元独立资料袋服务（不同端口，按任务注入排除文档）、独立后端与任务记忆存储。
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import websockets
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
WORK = HERE / "work"
PYTHON = str(ROOT / ".venv" / "Scripts" / "python.exe")
FROZEN = ROOT / "outputs" / "wm_eval" / "frozen"
MULTITURN = ROOT / "outputs" / "wm_eval_long" / "multiturn.json"
OLLAMA_EXE = Path("C:/Users/LUBIYUE/AppData/Local/Programs/Ollama/ollama.exe")

UNIT_PORTS = {
    "MT001": (8771, 8131),
    "MT002": (8772, 8132),
    "MT003": (8773, 8133),
}


def _load_env() -> dict[str, str]:
    values = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}
    env = os.environ.copy()
    for key in list(env):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            env.pop(key, None)
    env.update(values)
    return env


def build_env(unit_id: str, base_task: str, dossier_port: int, work_dir: Path) -> dict[str, str]:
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
                        "x-opencode-session": f"gpt-researcher-plan94-{unit_id.lower()}",
                        "User-Agent": "gpt-researcher/plan94",
                    },
                },
                ensure_ascii=False,
            ),
            "EMBEDDING": "ollama:bge-m3",
            "RETRIEVER": "custom",
            "RETRIEVER_ENDPOINT": f"http://127.0.0.1:{dossier_port}/search",
            "RETRIEVER_ARG_TASK": base_task,
            "MEMORY_ENABLED": "false",
            "MAX_ITERATIONS": "3",
            "CURATE_SOURCES": "false",
            "NO_PROXY": "localhost,127.0.0.1,::1",
            "REPORT_STORE_PATH": str(work_dir / "reports.json"),
            "TASK_MEMORY_STORE_PATH": str(work_dir / "task_memory.json"),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
        }
    )
    return env


def wait_http(url: str, timeout_s: int) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            r = httpx.get(url, timeout=3, trust_env=False)
            if r.status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(1.5)
    return False


def ensure_ollama(env: dict[str, str]):
    if wait_http("http://127.0.0.1:11434/api/tags", 3):
        return None
    log = open(WORK / "ollama_serve.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [str(OLLAMA_EXE), "serve"], cwd=str(ROOT), env=env,
        stdout=log, stderr=subprocess.STDOUT,
    )
    if not wait_http("http://127.0.0.1:11434/api/tags", 120):
        raise RuntimeError("ollama not ready")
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
    except Exception:
        pass


async def run_report_ws(
    backend_port: int,
    query: str,
    research_id: str,
    session_id: str,
    parent_research_id: str | None,
) -> dict[str, Any]:
    payload = {
        "task": query,
        "report_type": "research_report",
        "report_source": "web",
        "tone": "Objective",
        "research_id": research_id,
        "session_id": session_id,
    }
    if parent_research_id:
        payload["parent_research_id"] = parent_research_id
    url = f"ws://127.0.0.1:{backend_port}/ws"
    started = time.time()
    event_counts: dict[str, int] = {}
    errors: list[dict] = []
    path_output = None
    async with websockets.connect(url, max_size=None, open_timeout=30) as ws:
        await ws.send("start " + json.dumps(payload, ensure_ascii=False))
        deadline = time.time() + 1200
        while time.time() < deadline:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=30)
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
    return {
        "wall_sec": round(time.time() - started, 1),
        "event_counts": event_counts,
        "errors": errors,
        "path_output": path_output,
    }


def read_report_from_path(path_output: dict | None) -> str:
    if not path_output:
        return ""
    value = path_output.get("md")
    if not value:
        return ""
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = ROOT / candidate
    return candidate.read_text(encoding="utf-8", errors="replace") if candidate.is_file() else ""


def read_task_json(path_output: dict | None) -> dict:
    if not path_output or not path_output.get("json"):
        return {}
    candidate = Path(path_output["json"])
    if not candidate.is_absolute():
        candidate = ROOT / candidate
    try:
        return json.loads(candidate.read_text(encoding="utf-8"))
    except Exception:
        return {}


def run_unit(unit_id: str, unit_cfg: dict, expectations: dict, shared_env: dict[str, str]) -> dict:
    dossier_port, backend_port = UNIT_PORTS[unit_id]
    base_task = unit_cfg["base_task"]
    work_dir = WORK / unit_id
    (work_dir / "dossier").mkdir(parents=True, exist_ok=True)
    dossier_proc = None
    backend_proc = None
    results: dict[str, Any] = {
        "unit": unit_id,
        "base_task": base_task,
        "turns": [],
    }
    try:
        dossier_log = open(work_dir / "dossier_server.log", "w", encoding="utf-8")
        dossier_proc = subprocess.Popen(
            [
                PYTHON, str(HERE / "p138_b_dossier_server.py"),
                "--frozen", str(FROZEN),
                "--work", str(work_dir / "dossier"),
                "--port", str(dossier_port),
            ],
            cwd=str(ROOT), env=shared_env, stdout=dossier_log, stderr=subprocess.STDOUT,
        )
        if not wait_http(f"http://127.0.0.1:{dossier_port}/healthz", 60):
            raise RuntimeError(f"dossier server not ready for {unit_id}")
        backend_env = build_env(unit_id, base_task, dossier_port, work_dir)
        backend_log = open(work_dir / "backend.log", "w", encoding="utf-8")
        backend_proc = subprocess.Popen(
            [
                PYTHON, "-m", "uvicorn", "backend.server.app:app",
                "--host", "127.0.0.1", "--port", str(backend_port),
            ],
            cwd=str(ROOT), env=backend_env, stdout=backend_log, stderr=subprocess.STDOUT,
        )
        if not wait_http(f"http://127.0.0.1:{backend_port}/healthz", 90):
            raise RuntimeError(f"backend not ready for {unit_id}")

        dossier_log_path = work_dir / "dossier" / "server.jsonl"
        prev_research_id: str | None = None
        for turn_cfg in unit_cfg["turns"]:
            turn = int(turn_cfg["turn"])
            research_id = f"plan94-{unit_id}-t{turn}"
            exclude = list(turn_cfg.get("exclude_docs") or [])
            mode = "exclude_doc" if exclude else "clear"
            params: dict[str, Any] = {"task": base_task, "mode": mode}
            if exclude:
                params["docs"] = ",".join(exclude)
            httpx.get(
                f"http://127.0.0.1:{dossier_port}/inject",
                params=params,
                timeout=10,
                trust_env=False,
            )
            before_lines = (
                len(dossier_log_path.read_text(encoding="utf-8").splitlines())
                if dossier_log_path.is_file()
                else 0
            )
            report_meta = asyncio.run(
                run_report_ws(
                    backend_port=backend_port,
                    query=turn_cfg["query"],
                    research_id=research_id,
                    session_id=unit_id,
                    parent_research_id=prev_research_id if turn > 1 else None,
                )
            )
            after_text = (
                dossier_log_path.read_text(encoding="utf-8") if dossier_log_path.is_file() else ""
            )
            after_lines_list = after_text.splitlines()
            turn_log_lines = after_lines_list[before_lines:]
            slice_path = work_dir / f"turn{turn}_server.jsonl"
            slice_path.write_text("\n".join(turn_log_lines) + ("\n" if turn_log_lines else ""), encoding="utf-8")

            report = read_report_from_path(report_meta.get("path_output"))
            (HERE / f"{unit_id}_t{turn}_report.md").write_text(report, encoding="utf-8")
            task_json = read_task_json(report_meta.get("path_output"))
            content = task_json.get("content") or {}

            store_path = work_dir / "task_memory.json"
            snapshots = json.loads(store_path.read_text(encoding="utf-8")) if store_path.is_file() else {}
            snapshot = snapshots.get(research_id)
            if snapshot is not None:
                (HERE / f"{unit_id}_t{turn}_snapshot.json").write_text(
                    json.dumps(snapshot, ensure_ascii=False, indent=1), encoding="utf-8"
                )
            meta = {
                "unit": unit_id,
                "turn": turn,
                "research_id": research_id,
                "session_id": unit_id,
                "parent_research_id": prev_research_id if turn > 1 else None,
                "query": turn_cfg["query"],
                "exclude_docs": exclude,
                "wall_sec": report_meta.get("wall_sec"),
                "event_counts": report_meta.get("event_counts"),
                "errors": len(report_meta.get("errors") or []),
                "report_chars": len(report),
                "costs_usd": content.get("costs"),
                "retrieval_requests": len([line for line in turn_log_lines if line.strip()]),
                "dossier_log_slice": str(slice_path.relative_to(ROOT)),
                "snapshot_saved": snapshot is not None,
                "snapshot_reuse": (snapshot or {}).get("reuse"),
                "snapshot_session_id": (snapshot or {}).get("session_id"),
                "snapshot_parent_research_id": (snapshot or {}).get("parent_research_id"),
            }
            (HERE / f"{unit_id}_t{turn}_meta.json").write_text(
                json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8"
            )
            results["turns"].append(meta)
            prev_research_id = research_id
    finally:
        stop_proc(backend_proc)
        stop_proc(dossier_proc)
    return results


def main() -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    shared_env = _load_env()
    ollama_proc = None
    try:
        ollama_proc = ensure_ollama(shared_env)
        health = subprocess.run(
            [PYTHON, str(HERE / "p138_d_health.py")],
            cwd=str(ROOT), env=shared_env, capture_output=True, text=True, encoding="utf-8",
        )
        (HERE / "health_stdout.txt").write_text(health.stdout + health.stderr, encoding="utf-8")
        if health.returncode != 0:
            raise RuntimeError("health check failed")
        multi = json.loads(MULTITURN.read_text(encoding="utf-8"))
        expectations = json.loads((HERE / "expectations.json").read_text(encoding="utf-8"))
        started = time.time()
        unit_cfgs = multi["tasks"]
        results = []
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = [
                pool.submit(run_unit, unit["unit"], unit, expectations, shared_env)
                for unit in unit_cfgs
            ]
            for future in futures:
                results.append(future.result())
        results.sort(key=lambda row: row["unit"])
        summary = {
            "finished_at": datetime.now().isoformat(timespec="seconds"),
            "wall_sec": round(time.time() - started, 1),
            "model": (shared_env.get("OPENCODE_MODEL") or "deepseek-v4.1-flash"),
            "base_url": (shared_env.get("OPENCODE_BASE_URL") or "").rstrip("/"),
            "units": results,
        }
        (HERE / "multiturn_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        print(json.dumps(summary, ensure_ascii=False, indent=1))
        return 0
    except Exception as exc:
        (HERE / "e2e_error.txt").write_text(f"{type(exc).__name__}: {exc}", encoding="utf-8")
        print(f"ERROR: {type(exc).__name__}: {exc}")
        return 1
    finally:
        stop_proc(ollama_proc)


if __name__ == "__main__":
    raise SystemExit(main())
