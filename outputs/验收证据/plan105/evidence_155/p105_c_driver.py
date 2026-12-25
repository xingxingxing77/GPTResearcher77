# -*- coding: utf-8 -*-
"""plan/105：新会话卷/基线卷回归驱动器（只走 /api/chat，不直接改产品）。"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import p105_common as c

HERE = c.HERE
PLAN104_SESSIONS = c.ROOT / "outputs" / "plan104" / "evidence_154" / "sessions.json"


def git_head() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(c.ROOT), capture_output=True, text=True, timeout=10)
        return out.stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def build_store() -> dict[str, Any]:
    store = {}
    for task in ("PE02", "PE07"):
        rid = f"plan105-{task.lower()}-t1"
        snap = c.read_json(HERE / "inputs" / task / "backend_turn1_snapshot.json")
        snap["research_id"] = rid
        snap["session_id"] = "plan105-session-store"
        store[rid] = snap
    return store


def count_model_http_calls(log_path: Path) -> int:
    if not log_path.is_file():
        return 0
    text = log_path.read_text(encoding="utf-8", errors="replace")
    return len(re.findall(r"HTTP Request: POST .*chat/completions", text))


def run_turns(
    sessions: list[dict],
    work: Path,
    env: dict[str, str],
    out_dir: Path,
    progress_name: str,
    use_conversation_id: bool = True,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    calls_path = out_dir / "calls.jsonl"
    c.write_store(work / "task_memory.json", build_store())
    c.write_store(work / "reports.json", {})
    log_name = f"backend_{progress_name}.log"
    proc = c.start_backend(env, work, log_name)
    started = time.time()
    started_iso = datetime.now().isoformat(timespec="seconds")
    rows: list[dict] = []
    raw_rows: list[dict] = []
    abnormal_count = 0
    status_counts: Counter = Counter()
    try:
        for session in sessions:
            sid = session["session_id"]
            task = session["task"]
            report = c.load_report(task)
            rid = f"plan105-{task.lower()}-t1"
            conversation_id = f"plan105-conv-{sid}" if use_conversation_id else None
            messages: list[dict[str, str]] = []
            max_turns = session.get("_max_turns") or len(session["turns"])
            for turn_no, user_text in enumerate(session["turns"][:max_turns], start=1):
                messages.append({"role": "user", "content": user_text})
                input_chars = len(report) + sum(len(str(m.get("content") or "")) for m in messages)
                attempts_meta: list[dict] = []
                chosen_call: dict[str, Any] | None = None
                for attempt in (1, 2):
                    call = c.chat_messages(
                        report,
                        [dict(m) for m in messages],
                        research_id=rid,
                        session_id=sid,
                        conversation_id=conversation_id,
                    )
                    answer = c.chat_answer(call)
                    meta = c.chat_metadata(call)
                    error = c.chat_error(call)
                    status = call.get("status_code")
                    tool_calls = meta.get("tool_calls") or []
                    abnormal = bool(
                        status != 200
                        or error
                        or not str(answer or "").strip()
                        or tool_calls
                    )
                    raw_rows.append(
                        {
                            "session_id": sid,
                            "task": task,
                            "turn": turn_no,
                            "attempt": attempt,
                            "status_code": status,
                            "latency_sec": call.get("latency_sec"),
                            "error": error,
                            "abnormal": abnormal,
                            "request_body": call.get("request_body"),
                            "response": call.get("response"),
                        }
                    )
                    attempts_meta.append(
                        {
                            "attempt": attempt,
                            "status_code": status,
                            "latency_sec": call.get("latency_sec"),
                            "error": error,
                            "answer_chars": len(str(answer or "")),
                            "metadata": meta,
                            "abnormal": abnormal,
                        }
                    )
                    chosen_call = call
                    if not abnormal:
                        break
                    if attempt == 1:
                        abnormal_count += 1
                final_answer = c.chat_answer(chosen_call or {}) if chosen_call else ""
                final_meta = c.chat_metadata(chosen_call or {}) if chosen_call else {}
                final_error = c.chat_error(chosen_call or {}) if chosen_call else "no call"
                status = str(final_meta.get("short_term_memory_status") or ("no_id" if not conversation_id else "unknown"))
                status_counts[status] += 1
                row = {
                    "session_id": sid,
                    "task": task,
                    "kind": session.get("kind"),
                    "turn": turn_no,
                    "question": user_text,
                    "answer": final_answer,
                    "status_code": (chosen_call or {}).get("status_code"),
                    "latency_sec": (chosen_call or {}).get("latency_sec"),
                    "error": final_error,
                    "metadata": final_meta,
                    "short_term_memory_status": status,
                    "input_chars": input_chars,
                    "messages_count": len(messages),
                    "abnormal_attempts": [a for a in attempts_meta if a.get("abnormal")],
                    "attempts": attempts_meta,
                }
                rows.append(row)
                messages.append({"role": "assistant", "content": final_answer})
            print(
                json.dumps(
                    {
                        "session_id": sid,
                        "task": task,
                        "kind": session.get("kind"),
                        "turns_done": max_turns,
                        "abnormal_so_far": abnormal_count,
                        "status_counts": dict(status_counts),
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
    finally:
        c.stop_proc(proc)
    model_http_calls = count_model_http_calls(work / log_name)
    with calls_path.open("w", encoding="utf-8") as fh:
        for item in raw_rows:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    return {
        "started_at": started_iso,
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "wall_sec": round(time.time() - started, 1),
        "rows": rows,
        "raw_call_count": len(raw_rows),
        "model_http_call_count": model_http_calls,
        "short_term_status_counts": dict(status_counts),
        "abnormal_first_attempt_count": abnormal_count,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("new", "baseline"), default="new")
    g = parser.add_mutually_exclusive_group(required=True)
    g.add_argument("--pass-no", type=int, choices=(1, 2))
    g.add_argument("--smoke", action="store_true")
    args = parser.parse_args()

    if args.mode == "new":
        sessions_path = HERE / "sessions.json"
        frozen_path = HERE / "sessions_frozen.json"
    else:
        sessions_path = PLAN104_SESSIONS
        frozen_path = HERE.parents[1] / "plan104" / "evidence_154" / "sessions_frozen.json"
    if not sessions_path.is_file():
        raise SystemExit(f"missing {sessions_path}")
    exp = c.read_json(sessions_path)
    sessions = exp.get("sessions") or []

    if args.smoke:
        work = c.WORK / "smoke"
        work.mkdir(parents=True, exist_ok=True)
        env = c.build_env(
            {
                "TASK_MEMORY_STORE_PATH": str(work / "task_memory.json"),
                "REPORT_STORE_PATH": str(work / "reports.json"),
                "MULTI_AGENTS_TASK_PATH": str(work / "multi_agents_task.json"),
                "WORKING_MEMORY_TASK_MEMORY": "true",
                "WORKING_MEMORY_SESSION_REUSE": "true",
                "WORKING_MEMORY_SHORT_TERM": "true",
            }
        )
        first = dict(sessions[0])
        first["_max_turns"] = 3
        result = run_turns([first], work, env, HERE / "smoke", "smoke")
        rows = result["rows"]
        smoke = {
            "session_id": first["session_id"],
            "task": first["task"],
            "model": c.model_info(env),
            "rows": [
                {
                    "turn": r["turn"],
                    "status_code": r["status_code"],
                    "answer_chars": len(r["answer"]),
                    "metadata": r["metadata"],
                    "short_term_memory_status": r["short_term_memory_status"],
                    "error": r["error"],
                }
                for r in rows
            ],
            "abnormal_first_attempt_count": result["abnormal_first_attempt_count"],
            "model_http_call_count": result["model_http_call_count"],
            "wall_sec": result["wall_sec"],
            "counted_in_acceptance": False,
        }
        ok = (
            len(rows) == 3
            and all(r["status_code"] == 200 and str(r["answer"]).strip() for r in rows)
            and result["abnormal_first_attempt_count"] == 0
        )
        smoke["ok"] = ok
        (HERE / "smoke" / "smoke_result.json").write_text(json.dumps(smoke, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps({"smoke_ok": ok, "rows": len(rows), "abnormal": result["abnormal_first_attempt_count"]}, ensure_ascii=False))
        return 0 if ok else 1

    pass_no = args.pass_no
    label = f"pass{pass_no}" if args.mode == "new" else f"baseline_pass{pass_no}"
    work = c.WORK / label
    work.mkdir(parents=True, exist_ok=True)
    env = c.build_env(
        {
            "TASK_MEMORY_STORE_PATH": str(work / "task_memory.json"),
            "REPORT_STORE_PATH": str(work / "reports.json"),
            "MULTI_AGENTS_TASK_PATH": str(work / "multi_agents_task.json"),
            "WORKING_MEMORY_TASK_MEMORY": "true",
            "WORKING_MEMORY_SESSION_REUSE": "true",
            "WORKING_MEMORY_SHORT_TERM": "true",
        }
    )
    out_dir = HERE / "results" / label
    result = run_turns(sessions, work, env, out_dir, label)
    result.update(
        {
            "mode": args.mode,
            "pass": pass_no,
            "model": c.model_info(env),
            "git_head": git_head(),
            "session_count": len(sessions),
            "turn_count": len(result["rows"]),
            "sessions_sha256": (c.read_json(frozen_path).get("sha256") if frozen_path.is_file() else None),
            "sessions_path": str(sessions_path),
        }
    )
    (out_dir / "answers.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(
        json.dumps(
            {
                "mode": args.mode,
                "pass": pass_no,
                "rows": len(result["rows"]),
                "sessions": len(sessions),
                "abnormal": result["abnormal_first_attempt_count"],
                "model_http_calls": result["model_http_call_count"],
                "wall_sec": result["wall_sec"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
