# -*- coding: utf-8 -*-
"""plan/103：对话长度验收运行（两段 12 轮对话，改动前后各 1 遍）。"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

import p153_common as c

HERE = c.HERE
RESULTS = HERE / "results"
WORK = HERE / "work"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=("before", "after"), required=True)
    args = parser.parse_args()
    exp = json.loads((HERE / "expectations.json").read_text(encoding="utf-8"))
    work = WORK / f"{args.phase}_dialogue"
    work.mkdir(parents=True, exist_ok=True)
    store = {}
    for task in ("PE02", "PE07"):
        block = exp["tasks"][task]
        snap = c.load_snapshot(task)
        snap["research_id"] = block["research_id"]
        snap["session_id"] = block["session_id"]
        store[block["research_id"]] = snap
    c.write_store(work / "task_memory.json", store)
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
    proc = c.start_backend(env, work, "backend_dialogue.log")
    try:
        output = {"phase": args.phase, "model": c.model_info(env), "started_at": datetime.now().isoformat(timespec="seconds"), "tasks": {}}
        for task in ("PE02", "PE07"):
            block = exp["tasks"][task]
            dialogue = block["dialogue"]
            report = (HERE / block["report"]).read_text(encoding="utf-8")
            messages: list[dict[str, str]] = []
            turns_out = []
            for idx, turn in enumerate(dialogue["turns"], start=1):
                question = turn["content"]
                messages.append({"role": "user", "content": question})
                call = c.chat_messages(
                    report,
                    list(messages),
                    research_id=block["research_id"],
                    session_id=dialogue["session_id"],
                )
                answer = c.chat_answer(call)
                messages.append({"role": "assistant", "content": answer})
                row = {
                    "turn": idx,
                    "question": question,
                    "answer": answer,
                    "status_code": call.get("status_code"),
                    "metadata": c.chat_metadata(call),
                    "error": c.chat_error(call),
                    "latency_sec": call.get("latency_sec"),
                    "messages_len": len(messages),
                    "request_body": call.get("request_body"),
                    "response": call.get("response"),
                }
                turns_out.append(row)
                print(json.dumps({"task": task, "turn": idx, "status": row["status_code"], "chars": len(answer)}, ensure_ascii=False), flush=True)
            output["tasks"][task] = {
                "dialogue": dialogue,
                "report": block["report"],
                "turns": turns_out,
            }
        output["finished_at"] = datetime.now().isoformat(timespec="seconds")
        out_dir = RESULTS / args.phase
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "dialogue.json").write_text(json.dumps(output, ensure_ascii=False, indent=1), encoding="utf-8")
    finally:
        c.stop_proc(proc)
    print(json.dumps({"phase": args.phase, "tasks": 2, "turns": 24}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
