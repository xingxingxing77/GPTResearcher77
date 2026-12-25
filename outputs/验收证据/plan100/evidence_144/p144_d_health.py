# -*- coding: utf-8 -*-
"""plan/100 端到端验收前健康检查：Ollama、模型接口、提交号、冻结数据指纹。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from datetime import date
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent


def wait_json(url: str, timeout_s: int):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            r = httpx.get(url, timeout=3, trust_env=False)
            if r.status_code == 200:
                return r.json()
        except Exception:
            pass
        time.sleep(2)
    return None


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--code-root", default=str(ROOT))
    parser.add_argument("--out", default=str(HERE / "health_plan100.json"))
    args = parser.parse_args()
    code_root = Path(args.code_root).resolve()
    out_path = Path(args.out).resolve()
    load_dotenv(code_root / ".env")
    checks = {"date": date.today().isoformat(), "code_root": str(code_root)}
    tags = wait_json("http://127.0.0.1:11434/api/tags", 90)
    models = [str(item.get("name") or "") for item in (tags or {}).get("models", [])]
    checks["ollama_11434"] = {
        "status": 200 if tags is not None else "unreachable",
        "has_bge_m3": any(name.startswith("bge-m3") for name in models),
        "models": models,
    }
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
                    "x-opencode-session": "gpt-researcher-plan100-health",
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
            probe.update(
                {
                    "status": response.status_code,
                    "returned_model": body.get("model"),
                    "seconds": round(time.time() - started, 1),
                }
            )
        except Exception as exc:
            probe.update({"status": "error", "error": type(exc).__name__, "seconds": round(time.time() - started, 1)})
    checks["model_probe"] = probe
    checks["head"] = os.popen(f'git -C "{code_root}" rev-parse HEAD').read().strip()
    checks["dataset_sha256"] = _sha256(code_root / "outputs" / "wm_eval_long" / "multiturn.json")
    checks["base_frozen_tasks_sha256"] = _sha256(code_root / "outputs" / "wm_eval" / "frozen" / "tasks.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(checks, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(checks, ensure_ascii=False, indent=1))
    ok = (
        checks["ollama_11434"]["status"] == 200
        and checks["ollama_11434"]["has_bge_m3"]
        and probe.get("status") == 200
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
