# -*- coding: utf-8 -*-
"""plan/93 端到端验收前健康检查：Ollama、资料袋服务、模型接口、后端进程。"""
from __future__ import annotations

import json
import os
import time
from datetime import date
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")


def wait_status(url: str, timeout_s: int) -> int | None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            r = httpx.get(url, timeout=3, trust_env=False)
            if r.status_code == 200:
                return 200
        except Exception:  # noqa: BLE001
            pass
        time.sleep(2)
    return None


def wait_json(url: str, timeout_s: int):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            r = httpx.get(url, timeout=3, trust_env=False)
            if r.status_code == 200:
                return r.json()
        except Exception:  # noqa: BLE001
            pass
        time.sleep(2)
    return None


def main() -> int:
    checks = {"date": date.today().isoformat()}
    tags = wait_json("http://127.0.0.1:11434/api/tags", 90)
    models = [str(item.get("name") or "") for item in (tags or {}).get("models", [])]
    checks["ollama_11434"] = {
        "status": 200 if tags is not None else "unreachable",
        "has_bge_m3": any(name.startswith("bge-m3") for name in models),
        "models": models,
    }
    checks["dossier_8767"] = {"status": wait_status("http://127.0.0.1:8767/healthz", 60) or "unreachable"}

    base = (os.environ.get("OPENCODE_BASE_URL") or "").strip().rstrip("/")
    key = (os.environ.get("OPENCODE_API_KEY") or "").strip()
    model = (os.environ.get("OPENCODE_MODEL") or "deepseek-v4.1-flash").strip()
    probe = {"model": model, "base_url_set": bool(base), "api_key_set": bool(key)}
    if base and key:
        started = time.time()
        try:
            response = httpx.post(
                base + "/chat/completions",
                headers={
                    "Authorization": f"Bearer {key}",
                    "Content-Type": "application/json",
                    "x-opencode-session": "gpt-researcher-plan93-health",
                },
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": "只回复 OK"}],
                    "max_tokens": 16,
                    "temperature": 0,
                },
                timeout=90,
                trust_env=False,
            )
            body = response.json()
            returned = ((body.get("choices") or [{}])[0].get("message") or {}).get("content", "")
            probe.update(
                {
                    "status": response.status_code,
                    "returned_model": body.get("model"),
                    "content": str(returned)[:40],
                    "seconds": round(time.time() - started, 1),
                }
            )
        except Exception as exc:  # noqa: BLE001
            probe.update({"status": "error", "error": type(exc).__name__, "seconds": round(time.time() - started, 1)})
    checks["model_probe"] = probe
    checks["head"] = os.popen("git -C . rev-parse HEAD").read().strip()
    (HERE / "health_plan93.json").write_text(json.dumps(checks, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(checks, ensure_ascii=False, indent=1))
    ok = (
        checks["ollama_11434"]["status"] == 200
        and checks["ollama_11434"]["has_bge_m3"]
        and checks["dossier_8767"]["status"] == 200
        and probe.get("status") == 200
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
