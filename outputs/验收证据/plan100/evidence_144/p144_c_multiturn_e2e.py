# -*- coding: utf-8 -*-
"""plan/100 多轮端到端验收：3 个单元 × 3 次查询，经真实后端 WebSocket 接口。

支持改动前/改动后两次运行：
    python p144_c_multiturn_e2e.py --label baseline --code-root <7b37589 基线工作树>
    python p144_c_multiturn_e2e.py --label after    --code-root <plan100 工作树>

每个单元独立资料袋服务（不同端口，按任务注入排除文档）、独立后端与任务记忆存储。
"""
from __future__ import annotations

import argparse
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
MAIN_VENV_PYTHON = Path("E:/GPT Researcher/.venv/Scripts/python.exe")
PYTHON = str(MAIN_VENV_PYTHON if MAIN_VENV_PYTHON.is_file() else (ROOT / ".venv" / "Scripts" / "python.exe"))
OLLAMA_EXE = Path("C:/Users/LUBIYUE/AppData/Local/Programs/Ollama/ollama.exe")

UNIT_PORTS = {
    "MT001": (8792, 8101),
    "MT002": (8793, 8102),
    "MT003": (8794, 8103),
}


def _load_env(code_root: Path) -> dict[str, str]:
    values = {k: v for k, v in dotenv_values(code_root / ".env").items() if v is not None}
    env = os.environ.copy()
    for key in list(env):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            env.pop(key, None)
    env.update(values)
    return env


def build_env(
    unit_id: str,
    base_task: str,
    dossier_port: int,
    work_dir: Path,
    code_root: Path,
    label: str,
) -> dict[str, str]:
    base = _load_env(code_root)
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
                        "x-opencode-session": f"gpt-researcher-plan100-{label}-{unit_id.lower()}",
                        "User-Agent": "gpt-researcher/plan100",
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
            "PYTHONPATH": str(code_root),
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


def ensure_ollama(env: dict[str, str], work_dir: Path):
    if wait_http("http://127.0.0.1:11434/api/tags", 3):
        return None
    log = open(work_dir / "ollama_serve.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [str(OLLAMA_EXE), "serve"], cwd=str(work_dir), env=env,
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


def read_report_from_path(path_output: dict | None, code_root: Path) -> str:
    if not path_output:
        return ""
    value = path_output.get("md")
    if not value:
        return ""
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = code_root / candidate
    return candidate.read_text(encoding="utf-8", errors="replace") if candidate.is_file() else ""


def read_task_json(path_output: dict | None, code_root: Path) -> dict:
    if not path_output or not path_output.get("json"):
        return {}
    candidate = Path(path_output["json"])
    if not candidate.is_absolute():
        candidate = code_root / candidate
    try:
        return json.loads(candidate.read_text(encoding="utf-8"))
    except Exception:
        return {}


def run_unit(
    unit_id: str,
    unit_cfg: dict,
    expectations: dict,
    shared_env: dict[str, str],
    out_dir: Path,
    code_root: Path,
    label: str,
) -> dict:
    dossier_port, backend_port = UNIT_PORTS[unit_id]
    base_task = unit_cfg["base_task"]
    work_dir = out_dir / "work" / unit_id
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
                PYTHON, str(HERE / "p144_b_dossier_server.py"),
                "--frozen", str(code_root / "outputs" / "wm_eval" / "frozen"),
                "--work", str(work_dir / "dossier"),
                "--port", str(dossier_port),
            ],
            cwd=str(code_root), env=shared_env, stdout=dossier_log, stderr=subprocess.STDOUT,
        )
        if not wait_http(f"http://127.0.0.1:{dossier_port}/healthz", 60):
            raise RuntimeError(f"dossier server not ready for {unit_id}")
        backend_env = build_env(unit_id, base_task, dossier_port, work_dir, code_root, label)
        backend_log = open(work_dir / "backend.log", "w", encoding="utf-8")
        backend_proc = subprocess.Popen(
            [
                PYTHON, "-m", "uvicorn", "backend.server.app:app",
                "--host", "127.0.0.1", "--port", str(backend_port),
            ],
            cwd=str(code_root), env=backend_env, stdout=backend_log, stderr=subprocess.STDOUT,
        )
        if not wait_http(f"http://127.0.0.1:{backend_port}/healthz", 90):
            raise RuntimeError(f"backend not ready for {unit_id}")

        dossier_log_path = work_dir / "dossier" / "server.jsonl"
        prev_research_id: str | None = None
        for turn_cfg in unit_cfg["turns"]:
            turn = int(turn_cfg["turn"])
            research_id = f"plan100-{label}-{unit_id}-t{turn}"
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
            retrieval_queries = []
            for line in turn_log_lines:
                if not line.strip():
                    continue
                try:
                    retrieval_queries.append(json.loads(line).get("query") or "")
                except Exception:
                    retrieval_queries.append("")

            report = read_report_from_path(report_meta.get("path_output"), code_root)
            (out_dir / f"{unit_id}_t{turn}_report.md").write_text(report, encoding="utf-8")
            task_json = read_task_json(report_meta.get("path_output"), code_root)
            content = task_json.get("content") or {}

            store_path = work_dir / "task_memory.json"
            snapshots = json.loads(store_path.read_text(encoding="utf-8")) if store_path.is_file() else {}
            snapshot = snapshots.get(research_id)
            if snapshot is not None:
                (out_dir / f"{unit_id}_t{turn}_snapshot.json").write_text(
                    json.dumps(snapshot, ensure_ascii=False, indent=1), encoding="utf-8"
                )
            meta = {
                "label": label,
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
                "retrieval_queries": retrieval_queries,
                "dossier_log_slice": str(slice_path.relative_to(HERE)),
                "snapshot_saved": snapshot is not None,
                "snapshot_reuse": (snapshot or {}).get("reuse"),
                "snapshot_session_id": (snapshot or {}).get("session_id"),
                "snapshot_parent_research_id": (snapshot or {}).get("parent_research_id"),
            }
            (out_dir / f"{unit_id}_t{turn}_meta.json").write_text(
                json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8"
            )
            results["turns"].append(meta)
            prev_research_id = research_id
    finally:
        stop_proc(backend_proc)
        stop_proc(dossier_proc)
    return results


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", default="after", help="运行标签：baseline 或 after")
    parser.add_argument("--code-root", default=str(ROOT), help="被测代码根目录（基线或当前工作树）")
    args = parser.parse_args()
    code_root = Path(args.code_root).resolve()
    out_dir = HERE / args.label
    out_dir.mkdir(parents=True, exist_ok=True)
    shared_env = _load_env(code_root)
    ollama_proc = None
    try:
        ollama_proc = ensure_ollama(shared_env, out_dir)
        health = subprocess.run(
            [
                PYTHON, str(HERE / "p144_d_health.py"),
                "--code-root", str(code_root),
                "--out", str(out_dir / "health.json"),
            ],
            cwd=str(code_root), env=shared_env, capture_output=True, text=True, encoding="utf-8",
        )
        (out_dir / "health_stdout.txt").write_text(health.stdout + health.stderr, encoding="utf-8")
        if health.returncode != 0:
            raise RuntimeError("health check failed")
        multi = json.loads((code_root / "outputs" / "wm_eval_long" / "multiturn.json").read_text(encoding="utf-8"))
        expectations = json.loads((HERE / "expectations.json").read_text(encoding="utf-8"))
        started = time.time()
        unit_cfgs = multi["tasks"]
        results = []
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = [
                pool.submit(run_unit, unit["unit"], unit, expectations, shared_env, out_dir, code_root, args.label)
                for unit in unit_cfgs
            ]
            for future in futures:
                results.append(future.result())
        results.sort(key=lambda row: row["unit"])
        total_cost = sum(
            float(turn.get("costs_usd") or 0.0)
            for unit in results
            for turn in unit.get("turns") or []
        )
        summary = {
            "label": args.label,
            "code_root": str(code_root),
            "head": subprocess.run(
                ["git", "-C", str(code_root), "rev-parse", "HEAD"],
                capture_output=True, text=True, encoding="utf-8",
            ).stdout.strip(),
            "finished_at": datetime.now().isoformat(timespec="seconds"),
            "wall_sec": round(time.time() - started, 1),
            "model": (shared_env.get("OPENCODE_MODEL") or "deepseek-v4.1-flash"),
            "base_url": (shared_env.get("OPENCODE_BASE_URL") or "").rstrip("/"),
            "total_cost_usd": round(total_cost, 6),
            "total_retrieval_requests": sum(
                int(turn.get("retrieval_requests") or 0)
                for unit in results
                for turn in unit.get("turns") or []
            ),
            "units": results,
        }
        (out_dir / "multiturn_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        print(json.dumps(summary, ensure_ascii=False, indent=1))
        return 0
    except Exception as exc:
        (out_dir / "e2e_error.txt").write_text(f"{type(exc).__name__}: {exc}", encoding="utf-8")
        print(f"ERROR: {type(exc).__name__}: {exc}")
        return 1
    finally:
        stop_proc(ollama_proc)


if __name__ == "__main__":
    raise SystemExit(main())
