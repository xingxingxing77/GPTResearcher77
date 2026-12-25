# -*- coding: utf-8 -*-
"""plan/102 步骤 4–6：追问开/关、通道开/关与隔离对照（不改产品）。"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import p152_common as c

HERE = c.HERE
INPUTS = HERE / "inputs"
WORK = HERE / "work" / "followup"
RESULTS = HERE / "results"
EXPECTATIONS = HERE / "expectations.json"


def _load_expectations() -> dict[str, Any]:
    if not EXPECTATIONS.is_file():
        raise RuntimeError("expectations.json 不存在（需先独立出题冻结）")
    data = json.loads(EXPECTATIONS.read_text(encoding="utf-8"))
    for task in ("PE02", "PE07"):
        block = data.get("tasks", {}).get(task)
        if not isinstance(block, dict):
            raise RuntimeError(f"expectations 缺少任务 {task}")
        questions = block.get("questions") or []
        kinds = [q.get("kind") for q in questions]
        if len(questions) != 7 or kinds.count("report_missing_evidence_present") != 3 or kinds.count("report_present") != 2 or kinds.count("truly_absent") != 2:
            raise RuntimeError(f"{task} 题量/题型不符：{kinds}")
        if not isinstance(block.get("reuse_target_facts"), list) or len(block["reuse_target_facts"]) != 2:
            raise RuntimeError(f"{task} reuse_target_facts 需 2 条")
    for channel in ("multi_agent", "langgraph"):
        block = data.get("channel_questions", {}).get(channel)
        if not isinstance(block, dict) or not isinstance(block.get("question"), dict):
            raise RuntimeError(f"channel_questions 缺少 {channel}")
    return data


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _snap_for_store(task_block: dict[str, Any]) -> dict[str, Any]:
    snap = json.loads((HERE / task_block["snapshot"]).read_text(encoding="utf-8"))
    research_id = task_block["research_id"]
    snap["research_id"] = research_id
    snap["session_id"] = task_block["session_id"]
    return snap


def _store_paths(work: Path) -> dict[str, str]:
    return {
        "TASK_MEMORY_STORE_PATH": str(work / "task_memory.json"),
        "REPORT_STORE_PATH": str(work / "reports.json"),
        "MULTI_AGENTS_TASK_PATH": str(work / "multi_agents_task.json"),
    }


def _save_call(path: Path, call: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(call, ensure_ascii=False, indent=1), encoding="utf-8")


def _row(task: str, q: dict[str, Any], call: dict[str, Any], mode: str, phase: str) -> dict[str, Any]:
    return {
        "task": task,
        "phase": phase,
        "mode": mode,
        "id": q.get("id"),
        "kind": q.get("kind"),
        "question": q.get("question"),
        "standard_answer": q.get("standard_answer"),
        "evidence_location": q.get("evidence_location"),
        "report_contains_answer": q.get("report_contains_answer"),
        "answer": c.chat_answer(call),
        "metadata": c.chat_metadata(call),
        "status_code": call.get("status_code"),
        "latency_sec": call.get("latency_sec"),
        "research_id_sent": call.get("research_id_sent"),
        "session_id_sent": call.get("session_id_sent"),
        "call_file": None,
    }


def _run_followups(exp: dict[str, Any], mode: str, env_flags: dict[str, str]) -> list[dict[str, Any]]:
    work = WORK / mode
    work.mkdir(parents=True, exist_ok=True)
    store = {
        "plan101-pe02-t1": _snap_for_store(exp["tasks"]["PE02"]),
        "plan101-pe07-t1": _snap_for_store(exp["tasks"]["PE07"]),
        "plan101-pe07-lg-t1": _snap_for_store(exp["channel_questions"]["langgraph"]),
    }
    c.write_store(work / "task_memory.json", store)
    c.write_store(work / "reports.json", {})
    c.prepare_task_config(work)
    env = c.build_env({**_store_paths(work), **env_flags})
    proc = c.start_backend(env, work, f"backend_{mode}.log")
    rows: list[dict[str, Any]] = []
    try:
        for task in ("PE02", "PE07"):
            block = exp["tasks"][task]
            report = (HERE / block["report"]).read_text(encoding="utf-8")
            for q in block["questions"]:
                if mode == "on":
                    call = c.chat_once(
                        report,
                        q["question"],
                        research_id=block["research_id"],
                        session_id=block["session_id"],
                    )
                else:
                    call = c.chat_once(report, q["question"])
                call_file = RESULTS / "followup" / mode / f"{q['id']}.json"
                _save_call(call_file, call)
                row = _row(task, q, call, mode, "followup")
                row["call_file"] = str(call_file.relative_to(HERE)).replace("\\", "/")
                rows.append(row)
            # 追问关模式额外保存开关值；进程级开关见 runs.json

        for channel in ("multi_agent", "langgraph"):
            block = exp["channel_questions"][channel]
            q = block["question"]
            report = (HERE / block["report"]).read_text(encoding="utf-8")
            if mode == "on":
                call = c.chat_once(
                    report,
                    q["question"],
                    research_id=block["research_id"],
                    session_id=block["session_id"],
                )
            else:
                call = c.chat_once(report, q["question"])
            call_file = RESULTS / "channel" / mode / f"{channel}.json"
            _save_call(call_file, call)
            row = _row("PE07", q, call, mode, f"channel:{channel}")
            row["research_id_sent_expected"] = block["research_id"]
            row["session_id_sent_expected"] = block["session_id"]
            row["call_file"] = str(call_file.relative_to(HERE)).replace("\\", "/")
            rows.append(row)

        if mode == "on":
            # 两个隔离检查：错误研究编号、不同会话（均不带可命中的研究记忆）
            source_task = exp["tasks"]["PE07"]
            source_channel = exp["channel_questions"]["multi_agent"]
            report = (HERE / source_task["report"]).read_text(encoding="utf-8")
            q = source_channel["question"]
            wrong_id = c.chat_once(
                report,
                q["question"],
                research_id="plan102-missing-research",
            )
            _save_call(RESULTS / "isolation" / "wrong_research_id.json", wrong_id)
            row = _row("PE07", q, wrong_id, "isolation", "isolation:wrong_research_id")
            row["call_file"] = "results/isolation/wrong_research_id.json"
            rows.append(row)

            other_session = c.chat_once(
                report,
                q["question"],
                session_id="plan102-other-session",
            )
            _save_call(RESULTS / "isolation" / "different_session.json", other_session)
            row = _row("PE07", q, other_session, "isolation", "isolation:different_session")
            row["call_file"] = "results/isolation/different_session.json"
            rows.append(row)

            reuse_other = c.get_reuse(
                session_id="plan102-other-session",
                exclude_research_id="plan102-other-research",
            )
            _save_call(RESULTS / "isolation" / "different_session_reuse.json", reuse_other)

        # 记录本次模式的调用次数与耗时
        log_path = work / f"backend_{mode}.log"
        meta = {
            "mode": mode,
            "env_flags": env_flags,
            "http_model_calls": c.count_http_calls(log_path),
            "research_cost_lines": c.research_costs(log_path),
            "answers": len(rows),
        }
        _save_call(work / "phase_meta.json", meta)
        return rows
    finally:
        c.stop_proc(proc)


def main() -> int:
    exp = _load_expectations()
    RESULTS.mkdir(parents=True, exist_ok=True)
    started = time.time()
    runs: dict[str, Any] = {
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "expectations_sha256": _sha256(EXPECTATIONS),
        "workflow": "plan102 followup comparison",
        "model": c.model_info(c.build_env()),
        "phases": [],
    }
    all_rows: list[dict[str, Any]] = []
    on_flags = {
        "WORKING_MEMORY_TASK_MEMORY": "true",
        "WORKING_MEMORY_SESSION_REUSE": "true",
    }
    off_flags = {
        "WORKING_MEMORY_TASK_MEMORY": "false",
        "WORKING_MEMORY_SESSION_REUSE": "true",
    }
    try:
        on_rows = _run_followups(exp, "on", on_flags)
        all_rows.extend(on_rows)
        runs["phases"].append({"name": "memory_on", "answers": len(on_rows)})
        off_rows = _run_followups(exp, "off", off_flags)
        all_rows.extend(off_rows)
        runs["phases"].append({"name": "memory_off", "answers": len(off_rows)})
    except Exception as exc:  # noqa: BLE001
        runs["error"] = f"{type(exc).__name__}: {exc}"
        (RESULTS / "followup_error.txt").write_text(runs["error"], encoding="utf-8")
        raise
    finally:
        runs["finished_at"] = datetime.now().isoformat(timespec="seconds")
        runs["wall_sec"] = round(time.time() - started, 1)
        c.write_store(RESULTS / "followup_runs.json", runs)
        c.write_store(RESULTS / "followup_answers.json", {"answers": all_rows})
    print(json.dumps({"answers": len(all_rows), "wall_sec": runs["wall_sec"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
