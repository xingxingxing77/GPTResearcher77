# -*- coding: utf-8 -*-
"""计划 112 任务 5：追问 14 道常见题 + 4 道搜索边界题（有密钥替身/无密钥）各跑 1 遍。

记录每题模型调用次数、搜索接口调用次数、回答与前端元数据；不改产品。
"""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import p164_common as c

HERE = c.HERE
PLAN102_COPY = HERE / "plan102_copy"
PLAN103_COPY = HERE / "plan103_copy"
RESULTS = HERE / "results"
WORK = HERE / "work"
INJECT = HERE / "inject"


def load_expectations(base: Path) -> dict:
    return json.loads((base / "expectations.json").read_text(encoding="utf-8"))


def build_store(exp103: dict) -> dict:
    store: dict[str, Any] = {}
    for task in ("PE02", "PE07"):
        task_key = task.lower()
        snap_path = PLAN103_COPY / "inputs" / task / "backend_turn1_snapshot.json"
        for rid, sid in (
            (f"plan101-{task_key}-t1", f"plan101-{task_key}-t1"),
            (f"plan103-{task_key}-t1", f"plan103-{task_key}-s1"),
        ):
            snap = json.loads(snap_path.read_text(encoding="utf-8"))
            snap["research_id"] = rid
            snap["session_id"] = sid
            store[rid] = snap
    return store


def common_cases(exp102: dict) -> list[dict]:
    cases = []
    for task in ("PE02", "PE07"):
        block = exp102["tasks"][task]
        report_path = PLAN102_COPY / block["report"]
        report_text = report_path.read_text(encoding="utf-8")
        for q in block["questions"]:
            cases.append(
                {
                    "qid": q["id"],
                    "task": task,
                    "kind": q.get("kind"),
                    "source": "plan102",
                    "question": q["question"],
                    "standard_answer": q.get("standard_answer"),
                    "evidence_location": q.get("evidence_location"),
                    "report_text": report_text,
                    "report_path": block["report"],
                    "snapshot_used": block["snapshot"],
                    "research_id": block["research_id"],
                    "session_id": block["session_id"],
                }
            )
    return cases


def search_boundary_cases(exp103: dict) -> list[dict]:
    cases = []
    for task in ("PE02", "PE07"):
        block = exp103["tasks"][task]
        report_path = PLAN103_COPY / block["report"]
        report_text = report_path.read_text(encoding="utf-8")
        for q in block.get("search_boundary") or []:
            cases.append(
                {
                    "qid": q["id"],
                    "task": task,
                    "kind": "search_boundary",
                    "source": "plan103",
                    "question": q["question"],
                    "standard_answer": q.get("standard_answer"),
                    "expected_behavior": q.get("expected_behavior"),
                    "evidence_location": q.get("evidence_location"),
                    "report_text": report_text,
                    "report_path": block["report"],
                    "snapshot_used": block["snapshot"],
                    "research_id": block["research_id"],
                    "session_id": block["session_id"],
                }
            )
    return cases


def run_cases(
    cases: list[dict],
    work: Path,
    run_name: str,
    store: dict,
    *,
    extra_env: dict[str, str] | None = None,
    marker: Path | None = None,
) -> dict:
    work.mkdir(parents=True, exist_ok=True)
    store_path = work / "task_memory.json"
    c.write_store(store_path, store)
    c.write_store(work / "reports.json", {})
    c.prepare_task_config(work)
    env_extra = {
        "TASK_MEMORY_STORE_PATH": str(store_path),
        "REPORT_STORE_PATH": str(work / "reports.json"),
        "MULTI_AGENTS_TASK_PATH": str(work / "multi_agents_task.json"),
        "WORKING_MEMORY_TASK_MEMORY": "true",
        "WORKING_MEMORY_SESSION_REUSE": "true",
    }
    if extra_env:
        env_extra.update(extra_env)
    env = c.build_env(env_extra)
    log_name = f"backend_{run_name}.log"
    proc = c.start_backend(env, work, log_name)
    log_path = work / log_name
    started = datetime.now().isoformat(timespec="seconds")
    rows = []
    try:
        for index, case in enumerate(cases, 1):
            log_offset = log_path.stat().st_size if log_path.is_file() else 0
            marker_offset = marker.stat().st_size if marker and marker.is_file() else 0
            call = c.chat_once(
                case["report_text"],
                case["question"],
                research_id=case.get("research_id"),
                session_id=case.get("session_id"),
            )
            log_chunk, _ = c._read_from_offset(log_path, log_offset)
            model_calls = c.count_http_calls_in_text(log_chunk)
            search_calls = 0
            if marker:
                search_calls, _ = c.count_search_marker(marker, marker_offset)
            row = {
                "qid": case["qid"],
                "task": case.get("task"),
                "kind": case.get("kind"),
                "source": case.get("source"),
                "question": case["question"],
                "standard_answer": case.get("standard_answer"),
                "expected_behavior": case.get("expected_behavior"),
                "evidence_location": case.get("evidence_location"),
                "report": case.get("report_path"),
                "snapshot_used": case.get("snapshot_used"),
                "research_id_sent": case.get("research_id"),
                "session_id_sent": case.get("session_id"),
                "status_code": call.get("status_code"),
                "latency_sec": call.get("latency_sec"),
                "answer": c.chat_answer(call),
                "metadata": c.chat_metadata(call),
                "error": c.chat_error(call),
                "model_calls": model_calls,
                "search_calls": search_calls,
            }
            rows.append(row)
            raw_path = RESULTS / "raw" / run_name / f"{case['qid']}.json"
            raw_path.parent.mkdir(parents=True, exist_ok=True)
            raw_path.write_text(json.dumps(call, ensure_ascii=False, indent=1), encoding="utf-8")
            print(
                json.dumps(
                    {
                        "n": index,
                        "qid": row["qid"],
                        "status": row["status_code"],
                        "chars": len(row["answer"]),
                        "model_calls": model_calls,
                        "search_calls": search_calls,
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
    finally:
        c.stop_proc(proc)
    return {
        "run_name": run_name,
        "model": c.model_info(env),
        "started_at": started,
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "backend_log": f"work/{run_name}/{log_name}",
        "marker_file": str(marker) if marker else None,
        "rows": rows,
    }


def main() -> int:
    exp102 = load_expectations(PLAN102_COPY)
    exp103 = load_expectations(PLAN103_COPY)
    store = build_store(exp103)
    RESULTS.mkdir(parents=True, exist_ok=True)
    runs: dict[str, Any] = {
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "workflow": "plan112 followup regression (14 common + 4 search boundary)",
        "model": c.model_info(c.build_env()),
        "runs": {},
    }
    t0 = time.time()

    common = run_cases(
        common_cases(exp102),
        WORK / "common_p1",
        "common_p1",
        store,
    )
    (RESULTS / "common_p1.json").write_text(json.dumps(common, ensure_ascii=False, indent=1), encoding="utf-8")
    runs["runs"]["common_p1"] = {"rows": len(common["rows"])}

    boundary_cases = search_boundary_cases(exp103)

    no_key_work = WORK / "search_no_key_p1"
    no_key = run_cases(
        boundary_cases,
        no_key_work,
        "search_no_key_p1",
        store,
    )
    no_key["key_state"] = "no_key"
    (RESULTS / "search_boundary_no_key_p1.json").write_text(
        json.dumps(no_key, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    runs["runs"]["search_boundary_no_key_p1"] = {"rows": len(no_key["rows"])}

    key_work = WORK / "search_key_stub_p1"
    key_work.mkdir(parents=True, exist_ok=True)
    marker = key_work / "inject_marker.jsonl"
    if marker.exists():
        marker.unlink()
    key_env = {
        "PLAN103_INJECT": "search_stub",
        "PYTHONPATH": str(INJECT),
        "PLAN103_INJECT_MARKER": str(marker),
    }
    key_stub = run_cases(
        boundary_cases,
        key_work,
        "search_key_stub_p1",
        store,
        extra_env=key_env,
        marker=marker,
    )
    key_stub["key_state"] = "key_stub"
    key_stub["inject_marker"] = "work/search_key_stub_p1/inject_marker.jsonl"
    (RESULTS / "search_boundary_key_stub_p1.json").write_text(
        json.dumps(key_stub, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    runs["runs"]["search_boundary_key_stub_p1"] = {"rows": len(key_stub["rows"])}

    runs["finished_at"] = datetime.now().isoformat(timespec="seconds")
    runs["wall_sec"] = round(time.time() - t0, 1)
    (RESULTS / "runs.json").write_text(json.dumps(runs, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"wall_sec": runs["wall_sec"], "runs": runs["runs"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
