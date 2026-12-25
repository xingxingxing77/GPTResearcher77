# -*- coding: utf-8 -*-
"""plan/103：缺失与失败受控异常 10 项（改动前/后可运行；写失败与过期复用只在改动后跑）。

产出：results/<phase>/faults.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import p153_common as c

HERE = c.HERE
RESULTS = HERE / "results"
WORK = HERE / "work"
INJECT = HERE / "inject"
EVIDENCE_152 = c.ROOT / "outputs" / "plan102" / "evidence_152"


def load_expectations() -> dict:
    return json.loads((HERE / "expectations.json").read_text(encoding="utf-8"))


def load_plan102() -> dict:
    return json.loads((EVIDENCE_152 / "expectations.json").read_text(encoding="utf-8"))


def base_store() -> dict:
    out = {}
    for task in ("PE02", "PE07"):
        for rid, sid in (
            (f"plan101-{task.lower()}-t1", f"plan101-{task.lower()}-t1"),
            (f"plan103-{task.lower()}-t1", f"plan103-{task.lower()}-s1"),
        ):
            snap = c.load_snapshot(task)
            snap["research_id"] = rid
            snap["session_id"] = sid
            out[rid] = snap
    return out


def env_chat(work: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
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


def env_report(work: Path, store_path: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    base = {
        "TASK_MEMORY_STORE_PATH": str(store_path),
        "REPORT_STORE_PATH": str(work / "reports.json"),
        "MULTI_AGENTS_TASK_PATH": str(work / "multi_agents_task.json"),
        "RETRIEVER": "custom",
        "RETRIEVER_ENDPOINT": f"http://127.0.0.1:{c.DOSSIER_PORT}/search",
        "RETRIEVER_ARG_TASK": "PE02",
        "MAX_ITERATIONS": "3",
        "CURATE_SOURCES": "false",
        "WORKING_MEMORY_TASK_MEMORY": "true",
        "WORKING_MEMORY_SESSION_REUSE": "true",
    }
    if extra:
        base.update(extra)
    return c.build_env(base)


def prep_work(work: Path) -> None:
    work.mkdir(parents=True, exist_ok=True)
    c.write_store(work / "reports.json", {})
    c.prepare_task_config(work)


def row(qid: str, call: dict, extra: dict | None = None) -> dict:
    base = {
        "qid": qid,
        "status_code": call.get("status_code"),
        "answer": c.chat_answer(call),
        "metadata": c.chat_metadata(call),
        "error": c.chat_error(call),
        "latency_sec": call.get("latency_sec"),
        "research_id_sent": call.get("research_id_sent"),
        "session_id_sent": call.get("session_id_sent"),
        "request_body": call.get("request_body"),
        "response": call.get("response"),
    }
    if extra:
        base.update(extra)
    return base


def marker_lines(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except Exception:  # noqa: BLE001
            continue
    return out


def q_by_kind(exp102: dict, task: str, kind: str) -> dict:
    for q in exp102["tasks"][task]["questions"]:
        if q.get("kind") == kind:
            return q
    raise KeyError((task, kind))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=("before", "after"), required=True)
    args = parser.parse_args()
    exp = load_expectations()
    exp102 = load_plan102()
    out: dict = {"phase": args.phase, "started_at": datetime.now().isoformat(timespec="seconds"), "sections": {}}

    pe02_rep = q_by_kind(exp102, "PE02", "report_present")
    pe02_abs = q_by_kind(exp102, "PE02", "truly_absent")
    pe02_report = (HERE / "inputs" / "PE02" / "backend_turn1_report.md").read_text(encoding="utf-8")
    pe07_report = (HERE / "inputs" / "PE07" / "backend_turn1_report.md").read_text(encoding="utf-8")
    concurrency_terms = {t: exp["tasks"][t]["concurrency_terms"] for t in ("PE02", "PE07")}

    # 1) 缺快照（无密钥 2 题 + 有搜索密钥替身只记录）
    work = WORK / f"{args.phase}_fault_missing"
    prep_work(work)
    c.write_store(work / "task_memory.json", base_store())
    proc = c.start_backend(env_chat(work), work, "fault_missing.log")
    rows_missing = []
    try:
        for q, label in ((pe02_rep, "report_present"), (pe02_abs, "truly_absent")):
            call = c.chat_once(pe02_report, q["question"], research_id="plan103-missing-id")
            rows_missing.append(row(q["id"], call, {"label": label, "other_task_terms": concurrency_terms["PE07"]}))
    finally:
        c.stop_proc(proc)
    work_key = WORK / f"{args.phase}_fault_missing_key"
    prep_work(work_key)
    c.write_store(work_key / "task_memory.json", base_store())
    marker = work_key / "inject_marker.jsonl"
    proc = c.start_backend(
        env_chat(
            work_key,
            {
                "PLAN103_INJECT": "search_stub",
                "PYTHONPATH": str(INJECT),
                "PLAN103_INJECT_MARKER": str(marker),
            },
        ),
        work_key,
        "fault_missing_key.log",
    )
    try:
        call = c.chat_once(pe02_report, pe02_abs["question"], research_id="plan103-missing-id")
        rows_missing_key = [row(pe02_abs["id"], call, {"label": "truly_absent_key_stub"})]
    finally:
        c.stop_proc(proc)
    out["sections"]["missing_snapshot"] = {
        "rows": rows_missing,
        "key_stub_rows": rows_missing_key,
        "key_stub_markers": marker_lines(marker),
    }
    print(json.dumps({"section": "missing_snapshot", "rows": len(rows_missing), "key_rows": len(rows_missing_key)}, ensure_ascii=False), flush=True)

    # 2) 坏快照：写非法 JSON -> 追问 -> 提交新快照
    work = WORK / f"{args.phase}_fault_corrupt"
    prep_work(work)
    store_path = work / "task_memory.json"
    store_path.write_text("{not json", encoding="utf-8")
    proc = c.start_backend(env_chat(work), work, "fault_corrupt.log")
    rows_corrupt = []
    try:
        for q, label in ((pe02_rep, "report_present"), (pe02_abs, "truly_absent")):
            call = c.chat_once(pe02_report, q["question"], research_id="plan103-pe02-t1", session_id="plan103-pe02-s1")
            rows_corrupt.append(row(q["id"], call, {"label": label}))
        health_after = c.backend_health()
        post = c.post_snapshot(
            {
                "research_id": "plan103-new-snap",
                "session_id": "plan103-corrupt-session",
                "snapshot": {
                    "version": 1,
                    "research_id": "plan103-new-snap",
                    "facets": [],
                    "evidence": [],
                    "truncated": False,
                },
            }
        )
    finally:
        c.stop_proc(proc)
    backups = sorted(p.name for p in work.glob("task_memory.corrupt-*"))
    backup_contents = {name: (work / name).read_text(encoding="utf-8", errors="replace")[:60] for name in backups}
    try:
        new_store = json.loads(store_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        new_store = {"_read_error": repr(exc)}
    out["sections"]["corrupt_snapshot"] = {
        "rows": rows_corrupt,
        "health_after": health_after,
        "post_snapshot": post,
        "backup_files": backups,
        "backup_contents": backup_contents,
        "store_keys_after": list(new_store.keys()) if isinstance(new_store, dict) else None,
        "store_has_new": isinstance(new_store, dict) and "plan103-new-snap" in new_store,
    }
    print(json.dumps({"section": "corrupt_snapshot", "rows": len(rows_corrupt), "backups": len(backups)}, ensure_ascii=False), flush=True)

    # 3) 空响应：empty_once（有界重试成功）与 empty_always（固定备用回复）
    rows_empty = {}
    for mode in ("empty_once", "empty_always"):
        work = WORK / f"{args.phase}_fault_empty_{mode}"
        prep_work(work)
        c.write_store(work / "task_memory.json", base_store())
        marker = work / "inject_marker.jsonl"
        proc = c.start_backend(
            env_chat(work, {"PLAN103_INJECT": mode, "PYTHONPATH": str(INJECT), "PLAN103_INJECT_MARKER": str(marker)}),
            work,
            f"fault_empty_{mode}.log",
        )
        try:
            call = c.chat_once(pe02_report, pe02_rep["question"], research_id="plan103-pe02-t1", session_id="plan103-pe02-s1")
            rows_empty[mode] = row(pe02_rep["id"], call, {"markers": marker_lines(marker)})
        finally:
            c.stop_proc(proc)
    out["sections"]["empty_response"] = rows_empty
    print(json.dumps({"section": "empty_response", "modes": list(rows_empty.keys())}, ensure_ascii=False), flush=True)

    # 4) 模型异常：工具轮异常、普通补全异常、WebSocket 错误文本、恢复
    work = WORK / f"{args.phase}_fault_model_exc"
    prep_work(work)
    c.write_store(work / "task_memory.json", base_store())
    marker = work / "inject_marker_tools.jsonl"
    proc = c.start_backend(
        env_chat(
            work,
            {
                "PLAN103_INJECT": "model_exception_tools",
                "PLAN103_INJECT_SEARCH": "1",
                "PYTHONPATH": str(INJECT),
                "PLAN103_INJECT_MARKER": str(marker),
            },
        ),
        work,
        "fault_model_exc_tools.log",
    )
    try:
        call = c.chat_once(pe02_report, pe02_rep["question"], research_id="plan103-pe02-t1", session_id="plan103-pe02-s1")
        ws = c.ws_chat(pe02_report, [{"role": "user", "content": pe02_rep["question"]}], research_id="plan103-pe02-t1", session_id="plan103-pe02-s1")
        health_injected = c.backend_health()
    finally:
        c.stop_proc(proc)
    work_b = WORK / f"{args.phase}_fault_model_completion"
    prep_work(work_b)
    c.write_store(work_b / "task_memory.json", base_store())
    marker_b = work_b / "inject_marker_completion.jsonl"
    proc = c.start_backend(
        env_chat(work_b, {"PLAN103_INJECT": "model_exception_completion", "PYTHONPATH": str(INJECT), "PLAN103_INJECT_MARKER": str(marker_b)}),
        work_b,
        "fault_model_exc_completion.log",
    )
    try:
        call_b = c.chat_once(pe02_report, pe02_rep["question"], research_id="plan103-pe02-t1", session_id="plan103-pe02-s1")
        health_b = c.backend_health()
    finally:
        c.stop_proc(proc)
    work_c = WORK / f"{args.phase}_fault_model_recover"
    prep_work(work_c)
    c.write_store(work_c / "task_memory.json", base_store())
    proc = c.start_backend(env_chat(work_c), work_c, "fault_model_recover.log")
    try:
        call_recover = c.chat_once(pe02_report, pe02_rep["question"], research_id="plan103-pe02-t1", session_id="plan103-pe02-s1")
    finally:
        c.stop_proc(proc)
    out["sections"]["model_exception"] = {
        "tools_round": row(pe02_rep["id"], call, {"markers": marker_lines(marker), "health_after": health_injected}),
        "ws_error": ws,
        "completion_fallback": row(pe02_rep["id"], call_b, {"markers": marker_lines(marker_b), "health_after": health_b}),
        "recovered": row(pe02_rep["id"], call_recover),
    }
    print(json.dumps({"section": "model_exception", "tools_status": call.get("status_code"), "recover_status": call_recover.get("status_code")}, ensure_ascii=False), flush=True)

    # 4b) 工具轮失败后的回退补全输出额度抓包（检查 4000 -> 65536）
    work = WORK / f"{args.phase}_fault_fallback_probe"
    prep_work(work)
    c.write_store(work / "task_memory.json", base_store())
    marker = work / "inject_marker_fallback.jsonl"
    proc = c.start_backend(
        env_chat(work, {"PLAN103_INJECT": "tools_fallback_probe", "PYTHONPATH": str(INJECT), "PLAN103_INJECT_MARKER": str(marker)}),
        work,
        "fault_fallback_probe.log",
    )
    try:
        call_fb = c.chat_once(pe02_report, pe02_rep["question"], research_id="plan103-pe02-t1", session_id="plan103-pe02-s1")
    finally:
        c.stop_proc(proc)
    out["sections"]["fallback_token_probe"] = {
        "row": row(pe02_rep["id"], call_fb),
        "markers": marker_lines(marker),
    }
    print(json.dumps({"section": "fallback_token_probe", "status": call_fb.get("status_code"), "markers": len(marker_lines(marker))}, ensure_ascii=False), flush=True)

    # 5) 密钥两种状态（无密钥 8 题控制；有密钥结果见 search_boundary）
    work = WORK / f"{args.phase}_fault_key_nokey"
    prep_work(work)
    c.write_store(work / "task_memory.json", base_store())
    env = env_chat(work)
    proc = c.start_backend(env, work, "fault_key_nokey.log")
    rows_key = []
    log_path = work / "fault_key_nokey.log"
    try:
        for task, report in (("PE02", pe02_report), ("PE07", pe07_report)):
            for q in exp102["tasks"][task]["questions"]:
                if q.get("kind") not in ("report_present", "truly_absent"):
                    continue
                before = c.count_http_calls(log_path)
                call = c.chat_once(report, q["question"], research_id=f"plan103-{task.lower()}-t1", session_id=f"plan103-{task.lower()}-s1")
                time.sleep(0.6)
                after = c.count_http_calls(log_path)
                rows_key.append(row(q["id"], call, {"task": task, "kind": q.get("kind"), "http_calls_delta": max(0, after - before)}))
    finally:
        c.stop_proc(proc)
    out["sections"]["key_no_key_control"] = {"rows": rows_key}
    print(json.dumps({"section": "key_no_key_control", "rows": len(rows_key)}, ensure_ascii=False), flush=True)

    # 6) 重启
    work = WORK / f"{args.phase}_fault_restart"
    prep_work(work)
    c.write_store(work / "task_memory.json", base_store())
    proc = c.start_backend(env_chat(work), work, "fault_restart_1.log")
    try:
        call1 = c.chat_once(pe02_report, pe02_rep["question"], research_id="plan103-pe02-t1", session_id="plan103-pe02-s1")
    finally:
        c.stop_proc(proc)
    proc = c.start_backend(env_chat(work), work, "fault_restart_2.log")
    try:
        call2 = c.chat_once(pe02_report, pe02_rep["question"], research_id="plan103-pe02-t1", session_id="plan103-pe02-s1")
    finally:
        c.stop_proc(proc)
    out["sections"]["restart"] = {"first": row(pe02_rep["id"], call1), "second": row(pe02_rep["id"], call2)}
    print(json.dumps({"section": "restart", "first": call1.get("status_code"), "second": call2.get("status_code")}, ensure_ascii=False), flush=True)

    # 7) 并发（4 路 × 2 轮）
    work = WORK / f"{args.phase}_fault_concurrency"
    prep_work(work)
    c.write_store(work / "task_memory.json", base_store())
    proc = c.start_backend(env_chat(work), work, "fault_concurrency.log")
    rows_conc = []
    try:
        jobs = []
        for rnd in (1, 2):
            jobs.append(("PE02", "plan103-pe02-s1", pe02_report))
            jobs.append(("PE02", "plan103-pe02-s2", pe02_report))
            jobs.append(("PE07", "plan103-pe07-s3", pe07_report))
            jobs.append(("PE07", "plan103-pe07-s4", pe07_report))

        def _do(job):
            task, sid, report = job
            q = pe02_rep if task == "PE02" else q_by_kind(exp102, "PE07", "report_present")
            call = c.chat_once(report, q["question"], research_id=f"plan103-{task.lower()}-t1", session_id=sid)
            return row(q["id"], call, {"task": task, "session": sid})

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(_do, jobs))
        for item in results:
            other = "PE07" if item["task"] == "PE02" else "PE02"
            ans = item["answer"]
            item["other_task_terms_hit"] = [t for t in concurrency_terms[other] if t in ans]
            rows_conc.append(item)
    finally:
        c.stop_proc(proc)
    out["sections"]["concurrency"] = {"rows": rows_conc}
    print(json.dumps({"section": "concurrency", "rows": len(rows_conc)}, ensure_ascii=False), flush=True)

    # 8) 同会话旧报告（session 里后存了 PE07，却问 PE02 报告）
    work = WORK / f"{args.phase}_fault_old_report"
    prep_work(work)
    shared_store = {}
    a = c.load_snapshot("PE02")
    a["research_id"] = "plan103-ss-pe02"
    a["session_id"] = "plan103-shared-session"
    a["saved_at"] = "2026-12-18T10:00:00"
    b = c.load_snapshot("PE07")
    b["research_id"] = "plan103-ss-pe07"
    b["session_id"] = "plan103-shared-session"
    b["saved_at"] = "2026-12-18T11:00:00"
    shared_store["plan103-ss-pe02"] = a
    shared_store["plan103-ss-pe07"] = b
    c.write_store(work / "task_memory.json", shared_store)
    proc = c.start_backend(env_chat(work), work, "fault_old_report.log")
    rows_old = []
    try:
        for q in (q_by_kind(exp102, "PE02", "report_missing_evidence_present"), pe02_rep):
            call = c.chat_once(pe02_report, q["question"], session_id="plan103-shared-session")
            rows_old.append(row(q["id"], call, {"expected_note": "session 返回最新快照（PE07）；不得把 PE07 证据说成 PE02 的"}))
    finally:
        c.stop_proc(proc)
    out["sections"]["old_report_in_session"] = {"rows": rows_old}
    print(json.dumps({"section": "old_report_in_session", "rows": len(rows_old)}, ensure_ascii=False), flush=True)

    # 9) 状态五值中的 disabled / no_id（used/not_found/store_corrupt 见上）
    work = WORK / f"{args.phase}_fault_status"
    prep_work(work)
    c.write_store(work / "task_memory.json", base_store())
    proc = c.start_backend(env_chat(work, {"WORKING_MEMORY_TASK_MEMORY": "false"}), work, "fault_status_disabled.log")
    try:
        call_disabled = c.chat_once(pe02_report, pe02_rep["question"], research_id="plan103-pe02-t1", session_id="plan103-pe02-s1")
    finally:
        c.stop_proc(proc)
    proc = c.start_backend(env_chat(work), work, "fault_status_noid.log")
    try:
        call_noid = c.chat_once(pe02_report, pe02_rep["question"])
    finally:
        c.stop_proc(proc)
    out["sections"]["status_checks"] = {
        "disabled": row(pe02_rep["id"], call_disabled),
        "no_id": row(pe02_rep["id"], call_noid),
    }
    print(json.dumps({"section": "status_checks", "disabled_status": call_disabled.get("status_code"), "no_id_status": call_noid.get("status_code")}, ensure_ascii=False), flush=True)

    # 10) 写失败与过期复用（仅改动后；需真实生成 1 份报告 PE02）
    if args.phase == "after":
        frozen_tasks = json.loads((HERE / "inputs" / "frozen_tasks.json").read_text(encoding="utf-8"))
        pe02_query = next(t["query"] for t in frozen_tasks["tasks"] if t["task_id"] == "PE02")
        # 写失败
        work = WORK / "after_fault_write_failure"
        prep_work(work)
        blocked = work / "store_is_a_directory"
        blocked.mkdir(parents=True, exist_ok=True)
        dossier = None
        proc = None
        try:
            dossier = c.start_dossier(env_report(work, blocked), work)
            proc = c.start_backend(env_report(work, blocked), work, "fault_write_failure.log")
            report_res = asyncio.run(c.run_report_ws(pe02_query, "plan103-writefail-pe02", session_id="plan103-writefail-session"))
            report_text = c.read_report_from_path(report_res.get("path_output"))
            call = c.chat_once(report_text or pe02_report, pe02_rep["question"], research_id="plan103-writefail-pe02", session_id="plan103-writefail-session")
            log_text = (work / "fault_write_failure.log").read_text(encoding="utf-8", errors="replace") if (work / "fault_write_failure.log").is_file() else ""
            failure_lines = [ln for ln in log_text.splitlines() if ("任务记忆存储写入" in ln or "保存任务记忆快照" in ln)]
        finally:
            c.stop_proc(proc)
            c.stop_proc(dossier)
        out["sections"]["write_failure"] = {
            "report_wall_sec": report_res.get("wall_sec"),
            "report_errors": len(report_res.get("errors") or []),
            "report_chars": len(report_text),
            "failure_log_lines": failure_lines[:5],
            "followup": row(pe02_rep["id"], call),
        }
        print(json.dumps({"section": "write_failure", "report_chars": len(report_text), "errors": len(report_res.get("errors") or [])}, ensure_ascii=False), flush=True)

        # 过期复用
        work = WORK / "after_fault_expired_reuse"
        prep_work(work)
        parent_id = "plan103-expired-parent"
        parent_sid = "plan103-expired-session"
        parent = c.load_snapshot("PE02")
        parent["research_id"] = parent_id
        parent["session_id"] = parent_sid
        parent["saved_at"] = (datetime.now() - timedelta(days=31)).isoformat(timespec="seconds")
        c.write_store(work / "task_memory.json", {parent_id: parent})
        dossier = None
        proc = None
        try:
            dossier = c.start_dossier(env_report(work, work / "task_memory.json"), work)
            proc = c.start_backend(env_report(work, work / "task_memory.json"), work, "fault_expired_reuse.log")
            report_res2 = asyncio.run(
                c.run_report_ws(pe02_query, "plan103-expired-child", session_id=parent_sid, parent_research_id=parent_id)
            )
            report_text2 = c.read_report_from_path(report_res2.get("path_output"))
        finally:
            c.stop_proc(proc)
            c.stop_proc(dossier)
        try:
            store_after = json.loads((work / "task_memory.json").read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            store_after = {}
        child_snap = store_after.get("plan103-expired-child") or {}
        out["sections"]["expired_reuse"] = {
            "report_wall_sec": report_res2.get("wall_sec"),
            "report_errors": len(report_res2.get("errors") or []),
            "report_chars": len(report_text2),
            "child_snapshot": {
                "reuse": child_snap.get("reuse"),
                "reuse_evidence_count": len(child_snap.get("reuse_evidence") or []),
            },
        }
        print(json.dumps({"section": "expired_reuse", "report_chars": len(report_text2), "reuse": child_snap.get("reuse")}, ensure_ascii=False), flush=True)

    out["finished_at"] = datetime.now().isoformat(timespec="seconds")
    RESULTS.joinpath(args.phase).mkdir(parents=True, exist_ok=True)
    (RESULTS / args.phase / "faults.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"phase": args.phase, "sections": list(out["sections"].keys())}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
