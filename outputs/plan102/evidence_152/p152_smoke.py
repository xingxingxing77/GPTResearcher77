# -*- coding: utf-8 -*-
"""plan/102 步骤 3：单条不计入验收的追问冒烟（真实接口，开工作记忆）。"""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

import p152_common as c

HERE = c.HERE
OUT = HERE / "smoke"


def main() -> int:
    exp = json.loads((HERE / "expectations.json").read_text(encoding="utf-8"))
    work = OUT / "work"
    work.mkdir(parents=True, exist_ok=True)
    task = exp["tasks"]["PE02"]
    snap = json.loads((HERE / task["snapshot"]).read_text(encoding="utf-8"))
    snap["research_id"] = task["research_id"]
    snap["session_id"] = task["session_id"]
    c.write_store(work / "task_memory.json", {task["research_id"]: snap})
    c.write_store(work / "reports.json", {})
    c.prepare_task_config(work)
    env = c.build_env(
        {
            "TASK_MEMORY_STORE_PATH": str(work / "task_memory.json"),
            "REPORT_STORE_PATH": str(work / "reports.json"),
            "MULTI_AGENTS_TASK_PATH": str(work / "multi_agents_task.json"),
            "WORKING_MEMORY_TASK_MEMORY": "true",
            "WORKING_MEMORY_SESSION_REUSE": "true",
        }
    )
    q = task["questions"][0]
    report = (HERE / task["report"]).read_text(encoding="utf-8")
    started = time.time()
    proc = None
    try:
        proc = c.start_backend(env, work, "backend_smoke.log")
        call = c.chat_once(
            report,
            q["question"],
            research_id=task["research_id"],
            session_id=task["session_id"],
        )
        result = {
            "date": datetime.now().date().isoformat(),
            "model": c.model_info(env),
            "question_id": q.get("id"),
            "call": call,
            "answer": c.chat_answer(call),
            "metadata": c.chat_metadata(call),
            "wall_sec": round(time.time() - started, 1),
            "http_model_calls": c.count_http_calls(work / "backend_smoke.log"),
            "counted_in_acceptance": False,
        }
        (OUT / "smoke_result.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        print(json.dumps({
            "status_code": call.get("status_code"),
            "metadata": result["metadata"],
            "answer_chars": len(result["answer"]),
            "wall_sec": result["wall_sec"],
        }, ensure_ascii=False))
        return 0 if call.get("status_code") == 200 and result["metadata"].get("task_memory_used") is True else 1
    finally:
        c.stop_proc(proc)


if __name__ == "__main__":
    raise SystemExit(main())
