# -*- coding: utf-8 -*-
"""plan/103 步骤 103.2：健康检查（模型接口、本地资料服务、后端启动）。"""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

import httpx

import p153_common as c

HERE = c.HERE
OUT = HERE / "health_plan103.json"


def main() -> int:
    work = HERE / "work" / "health"
    work.mkdir(parents=True, exist_ok=True)
    env = c.build_env(
        {
            "TASK_MEMORY_STORE_PATH": str(work / "task_memory.json"),
            "REPORT_STORE_PATH": str(work / "reports.json"),
            "MULTI_AGENTS_TASK_PATH": str(work / "multi_agents_task.json"),
            "WORKING_MEMORY_TASK_MEMORY": "true",
            "WORKING_MEMORY_SESSION_REUSE": "true",
        }
    )
    info = c.model_info(env)
    result: dict = {"checked_at": datetime.now().isoformat(timespec="seconds"), "model": info}
    base = env.get("OPENAI_BASE_URL") or ""
    key = env.get("OPENAI_API_KEY") or ""
    try:
        response = httpx.get(
            f"{base}/models",
            headers={"Authorization": f"Bearer {key}"},
            timeout=30,
            trust_env=False,
        )
        data = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
        ids = [item.get("id") for item in (data.get("data") or []) if isinstance(item, dict)]
        result["model_gateway"] = {
            "ok": response.status_code == 200 and info["model"] in ids,
            "status_code": response.status_code,
            "model_listed": info["model"] in ids,
        }
    except Exception as exc:  # noqa: BLE001
        result["model_gateway"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    dossier_proc = None
    backend_proc = None
    try:
        started = time.time()
        dossier_proc = c.start_dossier(env, work)
        result["dossier_server"] = {
            "ok": True,
            "url": f"http://127.0.0.1:{c.DOSSIER_PORT}/healthz",
            "start_sec": round(time.time() - started, 1),
        }
    except Exception as exc:  # noqa: BLE001
        result["dossier_server"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    finally:
        c.stop_proc(dossier_proc)

    try:
        started = time.time()
        backend_proc = c.start_backend(env, work, "backend_health.log")
        result["backend"] = {
            "ok": True,
            "url": f"http://127.0.0.1:{c.BACKEND_PORT}/healthz",
            "start_sec": round(time.time() - started, 1),
        }
    except Exception as exc:  # noqa: BLE001
        result["backend"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    finally:
        c.stop_proc(backend_proc)

    ok = bool(
        result["model_gateway"].get("ok")
        and result["dossier_server"].get("ok")
        and result["backend"].get("ok")
    )
    result["all_ok"] = ok
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
