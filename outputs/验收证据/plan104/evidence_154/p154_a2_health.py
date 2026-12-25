# -*- coding: utf-8 -*-
"""plan/104：健康检查（模型网关 + 后端 /healthz）。"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import httpx

import p154_common as c


def main() -> int:
    work = c.WORK / "health"
    work.mkdir(parents=True, exist_ok=True)
    env = c.build_env(
        {
            "TASK_MEMORY_STORE_PATH": str(work / "task_memory.json"),
            "REPORT_STORE_PATH": str(work / "reports.json"),
            "MULTI_AGENTS_TASK_PATH": str(work / "multi_agents_task.json"),
            "WORKING_MEMORY_TASK_MEMORY": "true",
        }
    )
    info = c.model_info(env)
    result: dict = {"checked_at": datetime.now().isoformat(timespec="seconds"), "model": info}
    base = env.get("OPENAI_BASE_URL") or ""
    key = env.get("OPENAI_API_KEY") or ""
    try:
        resp = httpx.get(
            f"{base}/models",
            headers={"Authorization": f"Bearer {key}"},
            timeout=30,
            trust_env=False,
        )
        try:
            data = resp.json()
        except Exception:  # noqa: BLE001
            data = {}
        ids = [item.get("id") for item in (data.get("data") or []) if isinstance(item, dict)]
        result["model_gateway"] = {"ok": resp.status_code == 200 and info["model"] in ids, "status_code": resp.status_code, "model_listed": info["model"] in ids}
    except Exception as exc:  # noqa: BLE001
        result["model_gateway"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    c.write_store(work / "task_memory.json", {})
    c.write_store(work / "reports.json", {})
    proc = None
    try:
        proc = c.start_backend(env, work, "backend_health.log")
        result["backend"] = {"ok": True, "url": f"http://127.0.0.1:{c.BACKEND_PORT}/healthz"}
    except Exception as exc:  # noqa: BLE001
        result["backend"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    finally:
        c.stop_proc(proc)
    ok = bool(result["model_gateway"].get("ok") and result["backend"].get("ok"))
    result["all_ok"] = ok
    (c.HERE / "health_plan104.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
