# -*- coding: utf-8 -*-
"""门 2 开工健康检查 + 判定模型探测（不改产品）。"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(r"E:\GPT Researcher")
HERE = Path(__file__).resolve().parent
for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    if "=" in line and not line.strip().startswith("#"):
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())
for k in list(os.environ):
    if "PROXY" in k.upper() and k.upper() != "NO_PROXY":
        os.environ.pop(k, None)

sys.path.insert(0, str(ROOT))
from gpt_researcher.memory.gate_llm import make_anthropic_gate_call

async def main() -> int:
    result = {"date": datetime.now().isoformat(timespec="seconds")}
    # 1) Qdrant
    try:
        url = os.environ.get("MEMORY_QDRANT_URL", "").strip().rstrip("/")
        key = os.environ.get("QDRANT_API_KEY", "").strip()
        r = httpx.get(url + "/collections", headers={"api-key": key}, timeout=20, trust_env=False)
        cols = r.json().get("result", {}).get("collections", []) if r.status_code == 200 else []
        r2 = httpx.post(url + "/collections/gptr_memory_eval_v4_expanded2/points/count",
                        headers={"api-key": key}, json={"exact": True}, timeout=20, trust_env=False)
        count = r2.json().get("result", {}).get("count") if r2.status_code == 200 else None
        result["qdrant"] = {"ok": r.status_code == 200 and count == 243, "status": r.status_code, "collections": len(cols), "expanded2": count}
    except Exception as e:
        result["qdrant"] = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    # 2) reranker
    try:
        r = httpx.get("http://127.0.0.1:8081/healthz", timeout=10, trust_env=False)
        result["reranker"] = {"ok": r.status_code == 200, "status": r.status_code}
    except Exception as e:
        result["reranker"] = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    # 3) ollama
    try:
        r = httpx.get("http://127.0.0.1:11434/api/tags", timeout=10, trust_env=False)
        result["ollama"] = {"ok": r.status_code == 200, "status": r.status_code}
    except Exception as e:
        result["ollama"] = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    # 4) gate model probes: ARK (old) and current opencode via anthropic-style not possible -> show ARK status
    probes = {}
    for name, api_base, key_env, model in (
        ("ark_glm53", os.environ.get("ARK_BASE_URL", ""), "ARK_API_KEY", "glm-5.3-flash"),
    ):
        try:
            call = make_anthropic_gate_call(api_base=api_base, api_key_env=key_env, model=model, timeout_seconds=60)
            text = await call(messages=[{"role": "user", "content": "只回复：通过"}], max_tokens=512)
            probes[name] = {"ok": bool(text.strip()), "text": text[:60]}
        except Exception as e:
            probes[name] = {"ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}
    result["gate_model_probes"] = probes
    (HERE / "health_check.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0

if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
