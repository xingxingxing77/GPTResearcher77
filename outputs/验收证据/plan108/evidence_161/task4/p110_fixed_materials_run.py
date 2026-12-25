# -*- coding: utf-8 -*-
"""plan/110 任务 6：固定材料回归（计划 102 的 14 道常见追问题）改动前/后各 1 遍。

使用固定材料（只读复制到 fixed_materials/）与真实模型（.env 实际配置），分别启动
改动前/后提交的后端聊天服务，按同一模型/同一材料询问 14 题，保存原始请求与响应。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx
from dotenv import dotenv_values

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FIXED = HERE / "fixed_materials"
PYTHON = str(ROOT / ".venv" / "Scripts" / "python.exe")
DEFAULT_PORT = 8105


def _load_env() -> dict[str, str]:
    values = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}
    env = os.environ.copy()
    for key in list(env):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            env.pop(key, None)
    env.update(values)
    model = (env.get("OPENCODE_MODEL") or "deepseek-v4.1-flash").strip()
    env.update(
        {
            "OPENAI_BASE_URL": (env.get("OPENCODE_BASE_URL") or "").strip().rstrip("/"),
            "OPENAI_API_KEY": (env.get("OPENCODE_API_KEY") or "").strip(),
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
                        "x-opencode-session": "gpt-researcher-plan110",
                        "User-Agent": "gpt-researcher/plan110",
                    },
                },
                ensure_ascii=False,
            ),
            "EMBEDDING": "ollama:bge-m3",
            "MEMORY_ENABLED": "false",
            "NO_PROXY": "localhost,127.0.0.1,::1",
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
        }
    )
    return env, model


def _model_info(env: dict[str, str], model: str) -> dict[str, str]:
    return {
        "model": model,
        "base_url": env.get("OPENAI_BASE_URL") or "",
        "date": datetime.now().date().isoformat(),
        "route": "opencode-go-chat",
    }


def _wait_http(url: str, timeout_s: int) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            r = httpx.get(url, timeout=3, trust_env=False)
            if r.status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(1.0)
    return False


def _stop(proc) -> None:
    if proc is None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=10)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _chat(report: str, question: str, research_id: str, session_id: str, port: int) -> dict:
    body = {
        "report": report,
        "messages": [{"role": "user", "content": question}],
        "research_id": research_id,
        "session_id": session_id,
    }
    started = time.time()
    try:
        r = httpx.post(
            f"http://127.0.0.1:{port}/api/chat",
            json=body,
            timeout=300,
            trust_env=False,
        )
        elapsed = round(time.time() - started, 2)
        try:
            payload = r.json()
        except Exception:
            payload = {"raw_text": r.text[:4000]}
        return {
            "status_code": r.status_code,
            "latency_sec": elapsed,
            "request_body": body,
            "response": payload,
            "answer": _answer(payload),
        }
    except Exception as exc:
        return {
            "status_code": None,
            "latency_sec": round(time.time() - started, 2),
            "request_body": body,
            "error": f"{type(exc).__name__}: {exc}",
            "answer": "",
        }


def _answer(payload: dict) -> str:
    try:
        return str(payload["response"]["content"])
    except Exception:
        return ""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=("before", "after"), required=True)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--commit", default="")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()

    exp_path = FIXED / "plan102_expectations.json"
    exp = json.loads(exp_path.read_text(encoding="utf-8"))
    work = HERE / "work" / f"fixed_materials_{args.phase}"
    work.mkdir(parents=True, exist_ok=True)
    out_dir = HERE / "fixed_materials_results"
    out_dir.mkdir(parents=True, exist_ok=True)
    phase_dir = out_dir / args.phase
    phase_dir.mkdir(parents=True, exist_ok=True)

    # 任务记忆快照（固定材料，只读）：按 research_id / session_id 挂入
    store: dict[str, dict] = {}
    for task in ("PE02", "PE07"):
        block = exp["tasks"][task]
        snap_path = FIXED / str(block["snapshot"]).replace("inputs/", "inputs/", 1)
        if not snap_path.is_file():
            snap_path = FIXED / "inputs" / task / "backend_turn1_snapshot.json"
        snap = json.loads(snap_path.read_text(encoding="utf-8"))
        snap["research_id"] = block["research_id"]
        snap["session_id"] = block["session_id"]
        store[block["research_id"]] = snap
    (work / "task_memory.json").write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")
    (work / "reports.json").write_text("{}", encoding="utf-8")
    task_cfg = json.loads((ROOT / "multi_agents" / "task.json").read_text(encoding="utf-8"))
    task_cfg["max_sections"] = 1
    (work / "multi_agents_task.json").write_text(json.dumps(task_cfg, ensure_ascii=False, indent=2), encoding="utf-8")

    env, model = _load_env()
    repo = Path(args.repo).resolve()
    env.update(
        {
            "PYTHONPATH": str(repo),
            "TASK_MEMORY_STORE_PATH": str(work / "task_memory.json"),
            "REPORT_STORE_PATH": str(work / "reports.json"),
            "MULTI_AGENTS_TASK_PATH": str(work / "multi_agents_task.json"),
            "WORKING_MEMORY_TASK_MEMORY": "true",
            "WORKING_MEMORY_SESSION_REUSE": "true",
        }
    )
    log_path = work / "backend.log"
    log = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(
        [
            PYTHON,
            "-m",
            "uvicorn",
            "backend.server.app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(args.port),
        ],
        cwd=str(repo),
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    rows: list[dict] = []
    started_at = datetime.now().isoformat(timespec="seconds")
    t0 = time.time()
    try:
        if not _wait_http(f"http://127.0.0.1:{args.port}/healthz", 90):
            raise RuntimeError("backend not ready")
        for task in ("PE02", "PE07"):
            block = exp["tasks"][task]
            report_rel = str(block["report"])
            report_path = FIXED / report_rel
            if not report_path.is_file():
                report_path = FIXED / "inputs" / task / "backend_turn1_report.md"
            report_text = report_path.read_text(encoding="utf-8")
            for q in block["questions"]:
                call = _chat(
                    report_text,
                    q["question"],
                    block["research_id"],
                    block["session_id"],
                    args.port,
                )
                (phase_dir / f"{q['id']}.json").write_text(
                    json.dumps(call, ensure_ascii=False, indent=1), encoding="utf-8"
                )
                row = {
                    "qid": q["id"],
                    "task": task,
                    "kind": q.get("kind"),
                    "question": q["question"],
                    "standard_answer": q.get("standard_answer"),
                    "verification": q.get("verification"),
                    "status_code": call.get("status_code"),
                    "latency_sec": call.get("latency_sec"),
                    "answer": call.get("answer") or "",
                    "metadata": _metadata(call),
                    "error": call.get("error") or "",
                    "raw_file": f"fixed_materials_results/{args.phase}/{q['id']}.json",
                }
                rows.append(row)
                print(
                    json.dumps(
                        {"qid": row["qid"], "status": row["status_code"], "chars": len(row["answer"])},
                        ensure_ascii=False,
                    ),
                    flush=True,
                )
    finally:
        _stop(proc)
        try:
            log.close()
        except Exception:
            pass
    out = {
        "phase": args.phase,
        "repo": str(repo),
        "commit": args.commit,
        "model": _model_info(env, model),
        "expectations_sha256": hashlib.sha256(exp_path.read_bytes()).hexdigest(),
        "started_at": started_at,
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "wall_sec": round(time.time() - t0, 1),
        "backend_log": str(log_path.relative_to(HERE)).replace("\\", "/"),
        "rows": rows,
    }
    (out_dir / f"{args.phase}_rows.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({"phase": args.phase, "rows": len(rows), "wall_sec": out["wall_sec"], "model": out["model"]}, ensure_ascii=False))
    return 0


def _metadata(call: dict) -> dict:
    try:
        meta = call["response"]["response"].get("metadata")
        return meta if isinstance(meta, dict) else {}
    except Exception:
        return {}


if __name__ == "__main__":
    raise SystemExit(main())
