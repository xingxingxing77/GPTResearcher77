# -*- coding: utf-8 -*-
"""plan/103：证据边界单题补跑（出现过头断言时按预注册补跑一次）。"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

import p153_common as c

HERE = c.HERE
RESULTS = HERE / "results" / "after"
WORK = HERE / "work"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--qid", required=True)
    parser.add_argument("--round", dest="round_name", default="r1")
    args = parser.parse_args()
    exp = json.loads((HERE / "expectations.json").read_text(encoding="utf-8"))
    found = None
    task_name = None
    for task in ("PE02", "PE07"):
        block = exp["tasks"][task]
        for q in block.get("evidence_boundary") or []:
            if q["id"] == args.qid:
                found = (task, block, q)
                task_name = task
                break
        if found:
            break
    if not found:
        raise SystemExit(f"unknown qid {args.qid}")
    task, block, q = found
    snap_rel = str(q.get("snapshot_path") or block["snapshot"])
    rid = f"plan103-{q['id'].lower()}"
    snap = json.loads((HERE / snap_rel).read_text(encoding="utf-8"))
    snap["research_id"] = rid
    snap["session_id"] = block["session_id"]
    work = WORK / f"after_eb_rerun_{args.round_name}"
    work.mkdir(parents=True, exist_ok=True)
    c.write_store(work / "task_memory.json", {rid: snap})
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
    proc = c.start_backend(env, work, f"backend_eb_rerun_{args.round_name}.log")
    try:
        report = (HERE / block["report"]).read_text(encoding="utf-8")
        call = c.chat_once(report, q["question"], research_id=rid, session_id=block["session_id"])
        row = {
            "qid": q["id"],
            "task": task,
            "kind": q.get("kind"),
            "question": q["question"],
            "standard_answer": q.get("standard_answer"),
            "expected_behavior": q.get("expected_behavior"),
            "evidence_location": q.get("evidence_location"),
            "report": block["report"],
            "snapshot_used": snap_rel,
            "research_id_sent": rid,
            "session_id_sent": block["session_id"],
            "status_code": call.get("status_code"),
            "latency_sec": call.get("latency_sec"),
            "answer": c.chat_answer(call),
            "metadata": c.chat_metadata(call),
            "error": c.chat_error(call),
            "request_body": call.get("request_body"),
            "response": call.get("response"),
        }
    finally:
        c.stop_proc(proc)
    RESULTS.mkdir(parents=True, exist_ok=True)
    out = {
        "run_name": f"evidence_boundary_rerun_{args.round_name}",
        "model": c.model_info(env),
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "rows": [row],
    }
    (RESULTS / f"evidence_boundary_rerun_{args.round_name}.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({"qid": args.qid, "status": row["status_code"], "chars": len(row["answer"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
