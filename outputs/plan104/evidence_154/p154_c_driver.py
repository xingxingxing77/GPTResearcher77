# -*- coding: utf-8 -*-
"""plan/104：短期对话记忆现状基线驱动器。

用法：
  python p154_c_driver.py --pass-no 1
  python p154_c_driver.py --pass-no 2
  python p154_c_driver.py --smoke
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import p154_common as c

HERE = c.HERE


def git_head() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(c.ROOT), capture_output=True, text=True, timeout=10)
        return out.stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def build_store() -> dict[str, Any]:
    store = {}
    for task in ("PE02", "PE07"):
        rid = f"plan104-{task.lower()}-t1"
        snap = c.read_json(HERE / "inputs" / task / "backend_turn1_snapshot.json")
        snap["research_id"] = rid
        snap["session_id"] = "plan104-session-store"
        store[rid] = snap
    return store


def run_turns(
    sessions: list[dict],
    work: Path,
    env: dict[str, str],
    out_dir: Path,
    progress_name: str,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    calls_path = out_dir / "calls.jsonl"
    c.write_store(work / "task_memory.json", build_store())
    c.write_store(work / "reports.json", {})
    proc = c.start_backend(env, work, f"backend_{progress_name}.log")
    started = time.time()
    started_iso = datetime.now().isoformat(timespec="seconds")
    rows: list[dict] = []
    raw_rows: list[dict] = []
    abnormal_count = 0
    try:
        for session in sessions:
            sid = session["session_id"]
            task = session["task"]
            report = c.load_report(task)
            rid = f"plan104-{task.lower()}-t1"
            messages: list[dict[str, str]] = []
            max_turns = session.get("_max_turns") or len(session["turns"])
            for turn_no, user_text in enumerate(session["turns"][:max_turns], start=1):
                messages.append({"role": "user", "content": user_text})
                input_chars = len(report) + sum(len(str(m.get("content") or "")) for m in messages)
                attempts: list[dict] = []
                chosen_call: dict[str, Any] | None = None
                attempts_meta: list[dict] = []
                for attempt in (1, 2):
                    call = c.chat_messages(
                        report,
                        [dict(m) for m in messages],
                        research_id=rid,
                        session_id=sid,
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
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
    finally:
        c.stop_proc(proc)
    with calls_path.open("w", encoding="utf-8") as fh:
        for item in raw_rows:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    return {
        "started_at": started_iso,
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "wall_sec": round(time.time() - started, 1),
        "rows": rows,
        "raw_call_count": len(raw_rows),
        "abnormal_first_attempt_count": abnormal_count,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    g = parser.add_mutually_exclusive_group(required=True)
    g.add_argument("--pass-no", type=int, choices=(1, 2))
    g.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    sessions_path = HERE / "sessions.json"
    if not sessions_path.is_file():
        raise SystemExit("missing sessions.json (authoring not finished)")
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
                    "error": r["error"],
                }
                for r in rows
            ],
            "abnormal_first_attempt_count": result["abnormal_first_attempt_count"],
            "wall_sec": result["wall_sec"],
            "counted_in_baseline": False,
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
    work = c.WORK / f"pass{pass_no}"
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
    out_dir = HERE / "results" / f"pass{pass_no}"
    result = run_turns(sessions, work, env, out_dir, f"pass{pass_no}")
    result.update(
        {
            "pass": pass_no,
            "model": c.model_info(env),
            "git_head": git_head(),
            "session_count": len(sessions),
            "turn_count": len(result["rows"]),
            "sessions_sha256": (c.read_json(HERE / "sessions_frozen.json").get("sha256") if (HERE / "sessions_frozen.json").is_file() else None),
        }
    )
    (out_dir / "answers.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(
        json.dumps(
            {
                "pass": pass_no,
                "rows": len(result["rows"]),
                "sessions": len(sessions),
                "abnormal": result["abnormal_first_attempt_count"],
                "wall_sec": result["wall_sec"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
