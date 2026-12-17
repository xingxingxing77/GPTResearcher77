# -*- coding: utf-8 -*-
"""plan/98 验收前健康检查：Ollama、模型接口、提交号。"""
from __future__ import annotations

import json
import os
import time
from datetime import date
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent


def main() -> int:
    values = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}
    checks = {
        "date": date.today().isoformat(),
        "head": os.popen(f'git -C "{ROOT}" rev-parse HEAD').read().strip(),
    }
    try:
        r = httpx.get("http://127.0.0.1:11434/api/tags", timeout=5, trust_env=False)
        tags = r.json() if r.status_code == 200 else {}
        models = [str(item.get("name") or "") for item in tags.get("models", [])]
        checks["ollama_11434"] = {
            "status": r.status_code,
            "has_bge_m3": any(name.startswith("bge-m3") for name in models),
            "models": models,
        }
    except Exception as exc:
        checks["ollama_11434"] = {"status": "error", "error": type(exc).__name__}
    base = (values.get("OPENCODE_BASE_URL") or "").strip().rstrip("/")
    key = (values.get("OPENCODE_API_KEY") or "").strip()
    model = (values.get("OPENCODE_MODEL") or "deepseek-v4.1-flash").strip()
    probe = {"model": model, "base_url_set": bool(base), "api_key_set": bool(key)}
    if base and key:
        started = time.time()
        try:
            response = httpx.post(
                base + "/chat/completions",
                headers={
                    "Authorization": f"Bearer {key}",
                    "Content-Type": "application/json",
                    "x-opencode-session": "gpt-researcher-plan98-health",
                },
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": "只回复 OK"}],
                    "max_tokens": 16,
                    "temperature": 0,
                },
                timeout=60,
                trust_env=False,
            )
            body = response.json()
            probe.update(
                {
                    "status": response.status_code,
                    "returned_model": body.get("model"),
                    "seconds": round(time.time() - started, 2),
                }
            )
        except Exception as exc:
            probe.update(
                {
                    "status": "error",
                    "error": type(exc).__name__,
                    "seconds": round(time.time() - started, 2),
                }
            )
    checks["model_probe"] = probe
    (HERE / "health_plan98.json").write_text(
        json.dumps(checks, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps(checks, ensure_ascii=False, indent=1))
    ok = (
        checks.get("ollama_11434", {}).get("status") == 200
        and checks["ollama_11434"].get("has_bge_m3")
        and probe.get("status") == 200
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
