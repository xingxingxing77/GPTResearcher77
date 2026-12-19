# -*- coding: utf-8 -*-
"""plan/103：多智能体、LangGraph 通道回归（改动后 1 遍；开记忆 4 答＋关记忆 2 答）。"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import p153_common as c

HERE = c.HERE
RESULTS = HERE / "results" / "after"
WORK = HERE / "work"
EVIDENCE_152 = c.ROOT / "outputs" / "plan102" / "evidence_152"


def main() -> int:
    exp = json.loads((HERE / "expectations.json").read_text(encoding="utf-8"))
    exp102 = json.loads((EVIDENCE_152 / "expectations.json").read_text(encoding="utf-8"))
    channel_new = exp.get("channel_new") or {}
    channels = exp102["channel_questions"]

    # 构造 store：原有 PE07 快照 + 新构造快照
    work_open = WORK / "after_channels_open"
    work_open.mkdir(parents=True, exist_ok=True)
    store: dict = {}
    for rid, task, snap_name in (
        ("plan101-pe07-t1", "PE07", "inputs/PE07/backend_turn1_snapshot.json"),
        ("plan101-pe07-lg-t1", "PE07", "inputs/PE07/langgraph_turn1_snapshot.json"),
    ):
        snap = json.loads((HERE / snap_name).read_text(encoding="utf-8"))
        snap["research_id"] = rid
        snap["session_id"] = rid
        store[rid] = snap
    snap_paths = channel_new.get("snapshot_paths") or {}
    new_ids = {"multi_agent": "plan103-ch-ma", "langgraph": "plan103-ch-lg"}
    for channel, rid in new_ids.items():
        snap = json.loads((HERE / snap_paths[channel]).read_text(encoding="utf-8"))
        snap["research_id"] = rid
        snap["session_id"] = channels[channel]["session_id"]
        store[rid] = snap
    c.write_store(work_open / "task_memory.json", store)
    c.write_store(work_open / "reports.json", {})
    c.prepare_task_config(work_open)
    env_open = c.build_env(
        {
            "TASK_MEMORY_STORE_PATH": str(work_open / "task_memory.json"),
            "REPORT_STORE_PATH": str(work_open / "reports.json"),
            "MULTI_AGENTS_TASK_PATH": str(work_open / "multi_agents_task.json"),
            "WORKING_MEMORY_TASK_MEMORY": "true",
            "WORKING_MEMORY_SESSION_REUSE": "true",
        }
    )
    rows = []
    proc = c.start_backend(env_open, work_open, "backend_channels_open.log")
    try:
        for channel in ("multi_agent", "langgraph"):
            block = channels[channel]
            report = (HERE / block["report"]).read_text(encoding="utf-8")
            # 复用计划 102 的“报告未写证据有”题
            q = block["question"]
            call = c.chat_once(report, q["question"], research_id=block["research_id"], session_id=block["session_id"])
            rows.append(
                {
                    "channel": channel,
                    "memory": "on",
                    "qid": q.get("id"),
                    "kind": q.get("kind"),
                    "question": q["question"],
                    "standard_answer": q.get("standard_answer"),
                    "evidence_location": q.get("evidence_location"),
                    "report": block["report"],
                    "research_id_sent": block["research_id"],
                    "session_id_sent": block["session_id"],
                    "status_code": call.get("status_code"),
                    "answer": c.chat_answer(call),
                    "metadata": c.chat_metadata(call),
                    "error": c.chat_error(call),
                    "request_body": call.get("request_body"),
                    "response": call.get("response"),
                }
            )
            print(json.dumps({"channel": channel, "qid": q.get("id"), "status": call.get("status_code")}, ensure_ascii=False), flush=True)
            # 新出“答案在摘句之外”题
            call2 = c.chat_once(report, channel_new["question"], research_id=new_ids[channel], session_id=block["session_id"])
            rows.append(
                {
                    "channel": channel,
                    "memory": "on",
                    "qid": channel_new.get("id"),
                    "kind": "beyond_excerpt",
                    "question": channel_new["question"],
                    "standard_answer": channel_new.get("standard_answer"),
                    "expected_behavior": channel_new.get("expected_behavior"),
                    "report": block["report"],
                    "research_id_sent": new_ids[channel],
                    "session_id_sent": block["session_id"],
                    "status_code": call2.get("status_code"),
                    "answer": c.chat_answer(call2),
                    "metadata": c.chat_metadata(call2),
                    "error": c.chat_error(call2),
                    "request_body": call2.get("request_body"),
                    "response": call2.get("response"),
                }
            )
            print(json.dumps({"channel": channel, "qid": channel_new.get("id"), "status": call2.get("status_code")}, ensure_ascii=False), flush=True)
    finally:
        c.stop_proc(proc)

    # 关记忆：不带研究/会话编号，开关关闭
    work_off = WORK / "after_channels_off"
    work_off.mkdir(parents=True, exist_ok=True)
    c.write_store(work_off / "task_memory.json", store)
    c.write_store(work_off / "reports.json", {})
    c.prepare_task_config(work_off)
    env_off = c.build_env(
        {
            "TASK_MEMORY_STORE_PATH": str(work_off / "task_memory.json"),
            "REPORT_STORE_PATH": str(work_off / "reports.json"),
            "MULTI_AGENTS_TASK_PATH": str(work_off / "multi_agents_task.json"),
            "WORKING_MEMORY_TASK_MEMORY": "false",
            "WORKING_MEMORY_SESSION_REUSE": "false",
        }
    )
    proc = c.start_backend(env_off, work_off, "backend_channels_off.log")
    try:
        for channel in ("multi_agent", "langgraph"):
            block = channels[channel]
            report = (HERE / block["report"]).read_text(encoding="utf-8")
            q = block["question"]
            call = c.chat_once(report, q["question"])
            rows.append(
                {
                    "channel": channel,
                    "memory": "off",
                    "qid": q.get("id"),
                    "kind": q.get("kind"),
                    "question": q["question"],
                    "standard_answer": q.get("standard_answer"),
                    "evidence_location": q.get("evidence_location"),
                    "report": block["report"],
                    "research_id_sent": None,
                    "session_id_sent": None,
                    "status_code": call.get("status_code"),
                    "answer": c.chat_answer(call),
                    "metadata": c.chat_metadata(call),
                    "error": c.chat_error(call),
                    "request_body": call.get("request_body"),
                    "response": call.get("response"),
                }
            )
            print(json.dumps({"channel": channel, "memory": "off", "qid": q.get("id"), "status": call.get("status_code")}, ensure_ascii=False), flush=True)
    finally:
        c.stop_proc(proc)

    RESULTS.mkdir(parents=True, exist_ok=True)
    out = {
        "model": c.model_info(env_open),
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "rows": rows,
    }
    (RESULTS / "channels.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"rows": len(rows), "open": sum(1 for r in rows if r["memory"] == "on"), "off": sum(1 for r in rows if r["memory"] == "off")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
