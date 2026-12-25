# -*- coding: utf-8 -*-
"""补跑合并验收剩余 2 次，使样本恰为 15 次（用户 2026-12-23 裁定）。"""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import exam_common as c

HERE = Path(__file__).resolve().parents[1]
FROZEN = HERE / "exam_frozen"
RESULTS = HERE / "results"
WORK = HERE / "work"

CONFIGS = {
    "A_fetch_off": {"FETCH_SHARING": "off", "PLAN_MERGED_CALL": "true", "ANSWER_GAP_CLOSURE": "false"},
    "B_plan_two_step": {"FETCH_SHARING": "on", "PLAN_MERGED_CALL": "false", "ANSWER_GAP_CLOSURE": "false"},
    "C_default_closed": {"FETCH_SHARING": "on", "PLAN_MERGED_CALL": "true", "ANSWER_GAP_CLOSURE": "false"},
    "D_closure_on": {"FETCH_SHARING": "on", "PLAN_MERGED_CALL": "true", "ANSWER_GAP_CLOSURE": "true"},
}


def main() -> int:
    exp = json.loads((FROZEN / "expectations.json").read_text(encoding="utf-8"))
    qmap = {str(q["qid"]): q for q in exp["questions"]}
    jobs = [
        {"config": "D_closure_on", "qid": "C04", "run": 1},
        {"config": "A_fetch_off", "qid": "C03", "run": 1},
    ]
    WORK.mkdir(parents=True, exist_ok=True)
    env = c.load_env()
    base_env = c.build_env(dossier_port=c.DOSSIER_PORT, task_id="C04")
    ollama_proc = None
    dossier_proc = None
    try:
        ollama_proc = c.ensure_ollama(env, WORK)
        dossier_proc = c.start_dossier(env, WORK, FROZEN, c.DOSSIER_PORT, server_name="exam_server_links.py")
        started = time.time()
        for job in jobs:
            qid = job["qid"]
            config = job["config"]
            out_path = RESULTS / config / f"{qid}_p{job['run']}.json"
            if out_path.is_file():
                existing = json.loads(out_path.read_text(encoding="utf-8"))
                if existing.get("ok") and int(existing.get("report_chars") or 0) > 0:
                    print(json.dumps({"skip": str(out_path)}, ensure_ascii=False))
                    continue
            full_job = {
                "config": config,
                "qid": qid,
                "run": job["run"],
                "query": str(qmap[qid]["question"]),
                "env_flags": CONFIGS[config],
            }
            result = c.run_job(
                full_job,
                out_path=out_path,
                work_root=WORK,
                frozen=FROZEN,
                dossier_port=c.DOSSIER_PORT,
            )
            print(json.dumps({
                "config": config, "qid": qid, "ok": result.get("ok"),
                "report_chars": result.get("report_chars"), "wall_seconds": result.get("wall_seconds"),
                "error": result.get("error"),
            }, ensure_ascii=False), flush=True)
        print(json.dumps({"wall_sec": round(time.time() - started, 1)}, ensure_ascii=False))
        return 0
    finally:
        c.stop_proc(dossier_proc)
        c.stop_proc(ollama_proc)


if __name__ == "__main__":
    raise SystemExit(main())
