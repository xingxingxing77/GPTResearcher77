# -*- coding: utf-8 -*-
"""plan/99 阶段二健康检查：端口空闲、Ollama、模型接口与 LangGraph CLI。"""
from __future__ import annotations

import json
import os
import socket
import time
from datetime import datetime
from pathlib import Path

import httpx
from dotenv import dotenv_values

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) != 0


def main() -> int:
    env = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}
    checks: dict = {
        "date": datetime.now().date().isoformat(),
        "checked_at": datetime.now().isoformat(timespec="seconds"),
        "ports": {
            str(port): {"free": port_free(port)}
            for port in (8100, 3100, 8790, 2024)
        },
    }
    try:
        response = httpx.get("http://127.0.0.1:11434/api/tags", timeout=10, trust_env=False)
        tags = response.json()
        models = [str(item.get("name") or "") for item in (tags.get("models") or [])]
        checks["ollama"] = {
            "status": response.status_code,
            "has_bge_m3": any(name.startswith("bge-m3") for name in models),
            "model_count": len(models),
        }
    except Exception as exc:  # noqa: BLE001
        checks["ollama"] = {"status": None, "error": f"{type(exc).__name__}: {exc}"}

    base = (env.get("OPENCODE_BASE_URL") or "").strip().rstrip("/")
    key = (env.get("OPENCODE_API_KEY") or "").strip()
    model = (env.get("OPENCODE_MODEL") or "deepseek-v4.1-flash").strip()
    probe: dict = {"model": model, "base_url": base, "api_key_set": bool(key)}
    if base and key:
        started = time.time()
        try:
            response = httpx.post(
                base + "/chat/completions",
                headers={
                    "Authorization": f"Bearer {key}",
                    "Content-Type": "application/json",
                    "x-opencode-session": "gpt-researcher-plan99-health",
                },
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": "只回复 OK"}],
                    "max_tokens": 16,
                    "temperature": 0,
                },
                timeout=120,
                trust_env=False,
            )
            body = response.json()
            returned = ((body.get("choices") or [{}])[0].get("message") or {}).get("content", "")
            probe.update(
                {
                    "status": response.status_code,
                    "returned_model": body.get("model"),
                    "content": str(returned)[:60],
                    "seconds": round(time.time() - started, 1),
                }
            )
        except Exception as exc:  # noqa: BLE001
            probe.update({"status": None, "error": f"{type(exc).__name__}: {exc}", "seconds": round(time.time() - started, 1)})
    checks["model_probe"] = probe
    cli = ROOT / ".venv-langgraph" / "Scripts" / "langgraph.exe"
    checks["langgraph_cli"] = {"path": str(cli), "exists": cli.is_file()}
    checks["head"] = os.popen("git -C . rev-parse HEAD").read().strip()
    (HERE / "health_plan99.json").write_text(
        json.dumps(checks, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps(checks, ensure_ascii=False, indent=1))
    ok = (
        all(item["free"] for item in checks["ports"].values())
        and checks["ollama"].get("status") == 200
        and checks["ollama"].get("has_bge_m3") is True
        and probe.get("status") == 200
        and checks["langgraph_cli"]["exists"] is True
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
