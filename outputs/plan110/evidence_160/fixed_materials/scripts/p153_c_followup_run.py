# -*- coding: utf-8 -*-
"""plan/103：追问类验收运行（常见题回归、提问形态、证据边界、搜索边界）。

用法：
  python p153_c_followup_run.py --phase before --pass 1 --suite question_form
  python p153_c_followup_run.py --phase after --pass 1 --suite evidence_boundary
  python p153_c_followup_run.py --phase after --pass 1 --suite search_boundary
  python p153_c_followup_run.py --phase after --pass 1 --suite common

只输出计数与状态，不打印题面。
"""
from __future__ import annotations

import argparse
import json
import os
import time
from datetime import datetime
from pathlib import Path

import p153_common as c

HERE = c.HERE
EVIDENCE_152 = c.ROOT / "outputs" / "plan102" / "evidence_152"
RESULTS = HERE / "results"
WORK = HERE / "work"
INJECT = HERE / "inject"


def load_plan103() -> dict:
    return json.loads((HERE / "expectations.json").read_text(encoding="utf-8"))


def load_plan102() -> dict:
    return json.loads((EVIDENCE_152 / "expectations.json").read_text(encoding="utf-8"))


def build_store(exp: dict, constructed_ids: dict[str, str]) -> dict:
    store: dict = {}
    for task in ("PE02", "PE07"):
        for rid, sid in (
            (f"plan101-{task.lower()}-t1", f"plan101-{task.lower()}-t1"),
            (f"plan103-{task.lower()}-t1", f"plan103-{task.lower()}-s1"),
        ):
            snap = c.load_snapshot(task)
            snap["research_id"] = rid
            snap["session_id"] = sid
            store[rid] = snap
        block = exp["tasks"][task]
        for q in block.get("evidence_boundary") or []:
            cid = constructed_ids.get(q["id"])
            if not cid:
                continue
            snap_path = HERE / str(q.get("snapshot_path") or "")
            snap = json.loads(snap_path.read_text(encoding="utf-8"))
            snap["research_id"] = cid
            snap["session_id"] = f"plan103-{task.lower()}-s1"
            store[cid] = snap
    return store


def env_for(work: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    base = {
        "TASK_MEMORY_STORE_PATH": str(work / "task_memory.json"),
        "REPORT_STORE_PATH": str(work / "reports.json"),
        "MULTI_AGENTS_TASK_PATH": str(work / "multi_agents_task.json"),
        "WORKING_MEMORY_TASK_MEMORY": "true",
        "WORKING_MEMORY_SESSION_REUSE": "true",
    }
    if extra:
        base.update(extra)
    return c.build_env(base)


def run_cases(
    cases: list[dict],
    work: Path,
    run_name: str,
    extra_env: dict[str, str] | None = None,
) -> dict:
    work.mkdir(parents=True, exist_ok=True)
    c.write_store(work / "reports.json", {})
    c.prepare_task_config(work)
    env = env_for(work, extra_env)
    log_name = f"backend_{run_name}.log"
    proc = c.start_backend(env, work, log_name)
    started = datetime.now().isoformat(timespec="seconds")
    rows = []
    try:
        for case in cases:
            call = c.chat_once(
                case["report_text"],
                case["question"],
                research_id=case.get("research_id"),
                session_id=case.get("session_id"),
            )
            row = {
                "qid": case["qid"],
                "task": case.get("task"),
                "kind": case.get("kind"),
                "source": case.get("source"),
                "question": case["question"],
                "standard_answer": case.get("standard_answer"),
                "evidence_location": case.get("evidence_location"),
                "expected_behavior": case.get("expected_behavior"),
                "report": case.get("report_path"),
                "snapshot_used": case.get("snapshot_used"),
                "research_id_sent": case.get("research_id"),
                "session_id_sent": case.get("session_id"),
                "status_code": call.get("status_code"),
                "latency_sec": call.get("latency_sec"),
                "answer": c.chat_answer(call),
                "metadata": c.chat_metadata(call),
                "error": c.chat_error(call),
                "request_body": call.get("request_body"),
                "response": call.get("response"),
            }
            rows.append(row)
            print(json.dumps({"qid": row["qid"], "status": row["status_code"], "chars": len(row["answer"]), "meta_keys": sorted(row["metadata"].keys())}, ensure_ascii=False), flush=True)
    finally:
        c.stop_proc(proc)
    return {
        "run_name": run_name,
        "model": c.model_info(env),
        "started_at": started,
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "backend_log": log_name,
        "rows": rows,
    }


def common_cases(exp102: dict) -> list[dict]:
    cases = []
    for task in ("PE02", "PE07"):
        block = exp102["tasks"][task]
        report_path = EVIDENCE_152 / block["report"]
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


def new_cases(exp: dict, suite: str, constructed_ids: dict[str, str]) -> tuple[list[dict], list[dict]]:
    cases: list[dict] = []
    skipped: list[dict] = []
    for task in ("PE02", "PE07"):
        block = exp["tasks"][task]
        report_path = block["report"]
        report_text = (HERE / report_path).read_text(encoding="utf-8")
        rid = block["research_id"]
        sid = block["session_id"]
        snap_rel = block["snapshot"]
        if suite == "evidence_boundary":
            for q in block.get("evidence_boundary") or []:
                case_rid = constructed_ids.get(q["id"]) or rid
                snap_used = q.get("snapshot_path") or snap_rel
                cases.append(
                    {
                        "qid": q["id"],
                        "task": task,
                        "kind": q.get("kind"),
                        "source": "plan103",
                        "question": q["question"],
                        "standard_answer": q.get("standard_answer"),
                        "expected_behavior": q.get("expected_behavior"),
                        "evidence_location": q.get("evidence_location"),
                        "report_text": report_text,
                        "report_path": report_path,
                        "snapshot_used": snap_used,
                        "research_id": case_rid,
                        "session_id": sid,
                    }
                )
        else:
            for q in block.get(suite) or []:
                if q.get("premise_ok") is False:
                    skipped.append({"qid": q["id"], "task": task, "kind": q.get("kind"), "reason": q.get("premise_note")})
                    continue
                cases.append(
                    {
                        "qid": q["id"],
                        "task": task,
                        "kind": q.get("kind"),
                        "source": "plan103",
                        "question": q["question"],
                        "standard_answer": q.get("standard_answer"),
                        "expected_behavior": q.get("expected_behavior"),
                        "evidence_location": q.get("evidence_location"),
                        "report_text": report_text,
                        "report_path": report_path,
                        "snapshot_used": snap_rel,
                        "research_id": rid,
                        "session_id": sid,
                    }
                )
    return cases, skipped


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=("before", "after"), required=True)
    parser.add_argument("--pass", dest="pass_no", type=int, default=1)
    parser.add_argument("--suite", choices=("common", "question_form", "evidence_boundary", "search_boundary"), required=True)
    args = parser.parse_args()
    exp = load_plan103()
    exp102 = load_plan102()
    constructed_ids: dict[str, str] = {}
    for task in ("PE02", "PE07"):
        for q in exp["tasks"][task].get("evidence_boundary") or []:
            if str(q.get("snapshot_path") or "").startswith("constructed/"):
                constructed_ids[q["id"]] = f"plan103-{q['id'].lower()}"
    run_dir = RESULTS / args.phase
    run_dir.mkdir(parents=True, exist_ok=True)
    ts = f"p{args.pass_no}"
    if args.suite == "common":
        cases = common_cases(exp102)
        work = WORK / f"{args.phase}_common_{ts}"
        c.write_store(work / "task_memory.json", build_store(exp, constructed_ids))
        result = run_cases(cases, work, f"common_{ts}")
        stem = f"common_{ts}"
    elif args.suite == "search_boundary":
        cases, skipped = new_cases(exp, "search_boundary", constructed_ids)
        work_base = WORK / f"{args.phase}_search_{ts}"
        c.write_store(work_base / "task_memory.json", build_store(exp, constructed_ids))
        # 无密钥
        work_nokey = work_base / "no_key"
        work_nokey.mkdir(parents=True, exist_ok=True)
        c.write_store(work_nokey / "task_memory.json", build_store(exp, constructed_ids))
        result_nokey = run_cases(cases, work_nokey, f"search_nokey_{ts}")
        result_nokey["key_state"] = "no_key"
        result_nokey["skipped"] = skipped
        (run_dir / f"search_boundary_no_key_{ts}.json").write_text(json.dumps(result_nokey, ensure_ascii=False, indent=1), encoding="utf-8")
        # 有密钥（固定替身，不联网）
        work_key = work_base / "key_stub"
        work_key.mkdir(parents=True, exist_ok=True)
        c.write_store(work_key / "task_memory.json", build_store(exp, constructed_ids))
        marker = work_key / "inject_marker.jsonl"
        result_key = run_cases(
            cases,
            work_key,
            f"search_key_{ts}",
            {
                "PLAN103_INJECT": "search_stub",
                "PYTHONPATH": str(INJECT),
                "PLAN103_INJECT_MARKER": str(marker),
            },
        )
        result_key["key_state"] = "key_stub"
        result_key["skipped"] = skipped
        result_key["inject_marker"] = str(marker)
        (run_dir / f"search_boundary_key_stub_{ts}.json").write_text(json.dumps(result_key, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps({"suite": "search_boundary", "phase": args.phase, "pass": args.pass_no, "no_key": len(result_nokey["rows"]), "key_stub": len(result_key["rows"])}, ensure_ascii=False))
        return 0
    else:
        cases, skipped = new_cases(exp, args.suite, constructed_ids)
        work = WORK / f"{args.phase}_{args.suite}_{ts}"
        c.write_store(work / "task_memory.json", build_store(exp, constructed_ids))
        result = run_cases(cases, work, f"{args.suite}_{ts}")
        result["skipped"] = skipped
        stem = f"{args.suite}_{ts}"
    (run_dir / f"{stem}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"suite": args.suite, "phase": args.phase, "pass": args.pass_no, "rows": len(result["rows"]), "skipped": len(result.get("skipped") or [])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
