# -*- coding: utf-8 -*-
"""plan/93 端到端验收：真实后端接口跑 2 个固定任务（WebSocket 生成报告 → /api/chat 追问）。

启动顺序：Ollama（需要时）→ 本地资料袋服务（8767）→ 每个任务各启动一个后端（8123）。
所有原始响应、报告、快照、耗时写到本目录 work/ 与根目录。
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

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
WORK = HERE / "work"
PYTHON = str(ROOT / ".venv" / "Scripts" / "python.exe")
BACKEND_PORT = 8123
DOSSIER_PORT = 8767
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5r2" / "frozen"
OLLAMA_EXE = Path("C:/Users/LUBIYUE/AppData/Local/Programs/Ollama/ollama.exe")


def _load_env() -> dict[str, str]:
    values = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}
    env = os.environ.copy()
    for key in list(env):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            env.pop(key, None)
    env.update(values)
    return env


def build_env(task_id: str) -> dict[str, str]:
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
                        "x-opencode-session": f"gpt-researcher-plan93-{task_id.lower()}",
                        "User-Agent": "gpt-researcher/plan93",
                    },
                },
                ensure_ascii=False,
            ),
            "EMBEDDING": "ollama:bge-m3",
            "RETRIEVER": "custom",
            "RETRIEVER_ENDPOINT": f"http://127.0.0.1:{DOSSIER_PORT}/search",
            "RETRIEVER_ARG_TASK": task_id,
            "MEMORY_ENABLED": "false",
            "MAX_ITERATIONS": "3",
            "CURATE_SOURCES": "false",
            "NO_PROXY": "localhost,127.0.0.1,::1",
            "REPORT_STORE_PATH": str(WORK / "reports.json"),
            "TASK_MEMORY_STORE_PATH": str(WORK / "task_memory.json"),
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
        except Exception:  # noqa: BLE001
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


def start_dossier(env: dict[str, str]):
    (WORK / "dossier").mkdir(parents=True, exist_ok=True)
    log = open(WORK / "dossier_server.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [
            PYTHON, str(HERE / "p136_b_dossier_server.py"),
            "--frozen", str(FROZEN),
            "--work", str(WORK / "dossier"),
            "--port", str(DOSSIER_PORT),
        ],
        cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT,
    )
    if not wait_http(f"http://127.0.0.1:{DOSSIER_PORT}/healthz", 60):
        raise RuntimeError("dossier server not ready")
    return proc


def start_backend(task_id: str):
    env = build_env(task_id)
    log = open(WORK / f"backend_{task_id}.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [
            PYTHON, "-m", "uvicorn", "backend.server.app:app",
            "--host", "127.0.0.1", "--port", str(BACKEND_PORT),
        ],
        cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT,
    )
    if not wait_http(f"http://127.0.0.1:{BACKEND_PORT}/healthz", 90):
        raise RuntimeError(f"backend not ready for {task_id}")
    return proc, env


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


async def run_report_ws(task_id: str, research_id: str) -> dict[str, Any]:
    question = TASKS[task_id]["query"]
    payload = {
        "task": question,
        "report_type": "research_report",
        "report_source": "web",
        "tone": "Objective",
        "research_id": research_id,
    }
    url = f"ws://127.0.0.1:{BACKEND_PORT}/ws"
    started = time.time()
    event_counts: dict[str, int] = {}
    errors: list[dict] = []
    path_output = None
    received_report_chunks: list[str] = []
    async with websockets.connect(url, max_size=None, open_timeout=30) as ws:
        await ws.send("start " + json.dumps(payload, ensure_ascii=False))
        deadline = time.time() + 1200
        while time.time() < deadline:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=30)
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
            if msg_type == "report":
                received_report_chunks.append(str(data.get("output") or ""))
            elif msg_type == "path":
                path_output = data.get("output")
                break
            elif msg_type == "error" or (msg_type == "logs" and data.get("content") == "error"):
                errors.append(data)
    return {
        "wall_sec": round(time.time() - started, 1),
        "event_counts": event_counts,
        "errors": errors,
        "path_output": path_output,
        "streamed_chars": sum(len(x) for x in received_report_chunks),
        "started_at": datetime.now().isoformat(timespec="seconds"),
    }


def read_report_from_path(path_output: dict | None) -> str:
    if not path_output:
        return ""
    for key in ("md", "docx"):
        value = path_output.get(key)
        if not value:
            continue
        candidate = Path(value)
        if not candidate.is_absolute():
            candidate = ROOT / candidate
        if key == "md" and candidate.is_file():
            return candidate.read_text(encoding="utf-8", errors="replace")
    return ""


def read_task_json(path_output: dict | None) -> dict:
    if not path_output or not path_output.get("json"):
        return {}
    candidate = Path(path_output["json"])
    if not candidate.is_absolute():
        candidate = ROOT / candidate
    try:
        return json.loads(candidate.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def chat_once(report: str, question: str, research_id: str | None) -> dict[str, Any]:
    body: dict[str, Any] = {
        "report": report,
        "messages": [{"role": "user", "content": question}],
    }
    if research_id:
        body["research_id"] = research_id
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
            "question": question,
            "response": payload,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "status_code": None,
            "latency_sec": round(time.time() - started, 2),
            "research_id_sent": research_id,
            "question": question,
            "error": f"{type(exc).__name__}: {exc}",
        }


def snapshot_stats(snapshot: dict, task_id: str) -> dict:
    dossier_dir = FROZEN / "dossier" / task_id
    doc_texts = []
    if dossier_dir.is_dir():
        for path in sorted(dossier_dir.glob("*.md")):
            doc_texts.append(" ".join(path.read_text(encoding="utf-8").split()))
    evidence = snapshot.get("evidence") or []
    excerpts = [str(item.get("excerpt") or "") for item in evidence]
    excerpt_lengths = [len(text) for text in excerpts]
    return {
        "facets": len(snapshot.get("facets") or []),
        "evidence": len(evidence),
        "sub_queries": len(snapshot.get("sub_queries") or []),
        "bytes": len(json.dumps(snapshot, ensure_ascii=False).encode("utf-8")),
        "max_excerpt_chars": max(excerpt_lengths) if excerpt_lengths else 0,
        "has_empty_excerpt": any(not text for text in excerpts),
        "excerpt_within_300": all(len(text) <= 300 for text in excerpts),
        "truncated": snapshot.get("truncated"),
        "citation_ids": [item.get("citation_id") for item in evidence],
        "urls_present": all(bool(item.get("url")) for item in evidence),
        "excerpt_in_dossier": all(
            (not text) or any(text.rstrip("…")[:80] in doc for doc in doc_texts)
            for text in excerpts
        ),
    }


_TASKS_RAW = json.loads((FROZEN / "tasks.json").read_text(encoding="utf-8"))["tasks"]
TASKS = {task["task_id"]: task for task in _TASKS_RAW}
EXPECTATIONS = json.loads((HERE / "expectations.json").read_text(encoding="utf-8"))


async def run_task(task_id: str, proc_holder: dict) -> dict[str, Any]:
    research_id = f"plan93-{task_id}"
    result: dict[str, Any] = {"task_id": task_id, "research_id": research_id}
    proc, env = start_backend(task_id)
    proc_holder["backend"] = proc
    try:
        report_meta = await run_report_ws(task_id, research_id)
        report_meta["task_id"] = task_id
        report_meta["research_id"] = research_id
        (HERE / f"{task_id}_report_ws.json").write_text(
            json.dumps(report_meta, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        report = read_report_from_path(report_meta.get("path_output"))
        (HERE / f"{task_id}_report.md").write_text(report, encoding="utf-8")
        task_json = read_task_json(report_meta.get("path_output"))
        content = task_json.get("content") or {}
        report_meta["report_chars"] = len(report)
        report_meta["costs_usd"] = content.get("costs")

        store_path = WORK / "task_memory.json"
        snapshots = json.loads(store_path.read_text(encoding="utf-8")) if store_path.is_file() else {}
        snapshot = snapshots.get(research_id)
        if snapshot is not None:
            (HERE / f"{task_id}_snapshot.json").write_text(
                json.dumps(snapshot, ensure_ascii=False, indent=1), encoding="utf-8"
            )
            result["snapshot_stats"] = snapshot_stats(snapshot, task_id)
        else:
            result["snapshot_stats"] = None

        followups = {}
        for key in ("A", "B", "C"):
            spec = EXPECTATIONS["tasks"][task_id]["followups"][key]
            outcome = chat_once(report, spec["question"], research_id)
            outcome["kind"] = spec["kind"]
            (HERE / f"{task_id}_followup_{key}.json").write_text(
                json.dumps(outcome, ensure_ascii=False, indent=1), encoding="utf-8"
            )
            followups[key] = {
                "kind": spec["kind"],
                "status_code": outcome.get("status_code"),
                "latency_sec": outcome.get("latency_sec"),
                "metadata": ((outcome.get("response") or {}).get("response") or {}).get("metadata"),
            }
        control_question = EXPECTATIONS["tasks"][task_id]["followups"]["B"]["question"]
        control = chat_once(report, control_question, None)
        (HERE / f"{task_id}_control_no_id.json").write_text(
            json.dumps(control, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        result["followups"] = followups
        result["control"] = {
            "status_code": control.get("status_code"),
            "latency_sec": control.get("latency_sec"),
            "metadata": ((control.get("response") or {}).get("response") or {}).get("metadata"),
        }
        result["report_meta"] = {
            "wall_sec": report_meta.get("wall_sec"),
            "event_counts": report_meta.get("event_counts"),
            "errors": len(report_meta.get("errors") or []),
            "streamed_chars": report_meta.get("streamed_chars"),
            "report_chars": report_meta.get("report_chars"),
            "costs_usd": report_meta.get("costs_usd"),
        }
    finally:
        stop_proc(proc)
        proc_holder.pop("backend", None)
    return result


def main() -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    env = _load_env()
    ollama_proc = None
    dossier_proc = None
    proc_holder: dict[str, Any] = {}
    results = []
    started = time.time()
    try:
        ollama_proc = ensure_ollama(env)
        dossier_proc = start_dossier(env)
        health = subprocess.run(
            [PYTHON, str(HERE / "p136_d_health.py")],
            cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8",
        )
        (HERE / "health_stdout.txt").write_text(health.stdout + health.stderr, encoding="utf-8")
        if health.returncode != 0:
            raise RuntimeError("health check failed")
        for task_id in ("PE01", "PE02"):
            results.append(asyncio.run(run_task(task_id, proc_holder)))
        summary = {
            "finished_at": datetime.now().isoformat(timespec="seconds"),
            "wall_sec": round(time.time() - started, 1),
            "model": (env.get("OPENCODE_MODEL") or "deepseek-v4.1-flash"),
            "base_url": (env.get("OPENCODE_BASE_URL") or "").rstrip("/"),
            "tasks": results,
        }
        (HERE / "e2e_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        print(json.dumps(summary, ensure_ascii=False, indent=1))
        return 0
    except Exception as exc:  # noqa: BLE001
        (HERE / "e2e_error.txt").write_text(f"{type(exc).__name__}: {exc}", encoding="utf-8")
        print(f"ERROR: {type(exc).__name__}: {exc}")
        return 1
    finally:
        stop_proc(proc_holder.get("backend"))
        stop_proc(dossier_proc)
        stop_proc(ollama_proc)


if __name__ == "__main__":
    raise SystemExit(main())
