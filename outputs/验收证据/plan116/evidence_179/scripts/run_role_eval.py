# -*- coding: utf-8 -*-
"""计划 116 阶段一：选角色对去留评估的 40 次运行脚本（评测工装，不改产品）。"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import exam_common as c

HERE = Path(__file__).resolve().parents[1]
AUTHORING = HERE / "authoring"
RESULTS = HERE / "results"
WORK = HERE / "work"


def _extract_questions(exp: dict[str, Any]) -> list[dict[str, Any]]:
    candidates: list[Any] = []
    for key in ("questions", "tasks", "exam", "items"):
        value = exp.get(key)
        if isinstance(value, list):
            candidates = value
            break
        if isinstance(value, dict):
            candidates = list(value.values())
            break
    if not candidates:
        raise RuntimeError("expectations 里找不到题目列表")
    questions = []
    for item in candidates:
        if not isinstance(item, dict):
            continue
        qid = item.get("qid") or item.get("id") or item.get("task_id")
        text = item.get("question") or item.get("query") or item.get("prompt") or item.get("task")
        if qid is None and text is None:
            continue
        if qid is None or text is None:
            raise RuntimeError("题目缺少 qid 或题干")
        questions.append({"qid": str(qid), "query": str(text), "shape": item.get("shape") or ""})
    if not questions:
        raise RuntimeError("expectations 里没有有效题目")
    return questions


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exam-dir", default=str(AUTHORING))
    parser.add_argument("--expectations", default="")
    parser.add_argument("--passes", type=int, default=2)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    exam_dir = Path(args.exam_dir).resolve()
    exp_path = Path(args.expectations).resolve() if args.expectations else exam_dir / "expectations.json"
    exp = json.loads(exp_path.read_text(encoding="utf-8"))
    questions = _extract_questions(exp)
    model_identity = exp.get("model_identity") or exp.get("author_model") or ""
    if isinstance(model_identity, dict):
        model_identity = model_identity.get("model") or ""
    model_identity_file = exam_dir / "model_identity.json"
    if model_identity_file.is_file():
        model_identity = json.loads(model_identity_file.read_text(encoding="utf-8")).get("model") or model_identity
    if "deepseek-v4.1-flash" not in str(model_identity):
        raise SystemExit(f"出题模型不是 deepseek-v4.1-flash: {model_identity!r}")
    if not (exam_dir / "tasks.json").is_file():
        raise SystemExit(f"缺少 {exam_dir / 'tasks.json'}")

    RESULTS.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    env = c.load_env()
    base_env = c.build_env(dossier_port=c.DOSSIER_PORT, task_id=questions[0]["qid"])
    health: dict[str, Any] = {"date": datetime.now().date().isoformat(), "model": c.model_info(base_env)}
    ollama_proc = None
    dossier_proc = None
    try:
        ollama_proc = c.ensure_ollama(env, WORK)
        dossier_proc = c.start_dossier(env, WORK, exam_dir, c.DOSSIER_PORT)
        health.update(
            {
                "ollama": c.wait_http("http://127.0.0.1:11434/api/tags", 5),
                "dossier": c.wait_http(f"http://127.0.0.1:{c.DOSSIER_PORT}/healthz", 5),
            }
        )
        (HERE / "health_plan116.json").write_text(json.dumps(health, ensure_ascii=False, indent=1), encoding="utf-8")
        if not (health["ollama"] and health["dossier"]):
            raise RuntimeError(f"health check failed: {health}")

        jobs = []
        for run in range(1, args.passes + 1):
            for q in questions:
                for group in ("current", "fixed"):
                    jobs.append(
                        {
                            "config": group,
                            "group": group,
                            "qid": q["qid"],
                            "run": run,
                            "query": q["query"],
                            "env_flags": {"ANSWER_GAP_CLOSURE": "false"},
                        }
                    )
        manifest = {
            "plan": "116",
            "started_at": datetime.now().isoformat(timespec="seconds"),
            "model": c.model_info(base_env),
            "exam_dir": str(exam_dir),
            "expectations_sha256": hashlib.sha256(exp_path.read_bytes()).hexdigest(),
            "question_count": len(questions),
            "passes": args.passes,
            "job_count": len(jobs),
            "order": "for each pass, question, current then fixed",
        }
        (HERE / "run_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
        started = time.time()
        rows = []
        stopped_early = False
        for index, job in enumerate(jobs, 1):
            out_path = RESULTS / f"{job['qid']}_p{job['run']}_{job['group']}.json"
            result = None
            if args.resume and out_path.is_file():
                try:
                    candidate = json.loads(out_path.read_text(encoding="utf-8"))
                    if candidate.get("ok") and int(candidate.get("report_chars") or 0) > 0:
                        result = candidate
                except Exception:
                    result = None
            if result is None:
                result = c.run_job(
                    job,
                    out_path=out_path,
                    work_root=WORK,
                    frozen=exam_dir,
                    dossier_port=c.DOSSIER_PORT,
                )
            row = {
                "index": index,
                "qid": job["qid"],
                "run": job["run"],
                "group": job["group"],
                "ok": result.get("ok"),
                "report_chars": result.get("report_chars"),
                "wall_seconds": result.get("wall_seconds"),
                "attempts": result.get("_attempts"),
                "is_default_role": result.get("is_default_role"),
                "error": result.get("error"),
            }
            rows.append(row)
            current_fallbacks = sum(
                1 for r in rows if r["group"] == "current" and r.get("is_default_role")
            )
            (HERE / "runs_index.json").write_text(
                json.dumps({"elapsed_sec": round(time.time() - started, 1), "runs": rows}, ensure_ascii=False, indent=1),
                encoding="utf-8",
            )
            print(json.dumps(row, ensure_ascii=False), flush=True)
            if row["group"] == "current" and current_fallbacks >= 2:
                stopped_early = True
                stop_info = {
                    "stopped_early": True,
                    "reason": "current group default-role fallbacks reached 2 (user 2026-12-23 rule)",
                    "completed_runs": len(rows),
                    "current_fallbacks": current_fallbacks,
                    "elapsed_sec": round(time.time() - started, 1),
                }
                (HERE / "stopped_early.json").write_text(
                    json.dumps(stop_info, ensure_ascii=False, indent=1), encoding="utf-8"
                )
                print(json.dumps(stop_info, ensure_ascii=False), flush=True)
                break
        if stopped_early:
            return 2
        return 0 if all(r["ok"] for r in rows) else 1
    finally:
        c.stop_proc(dossier_proc)
        c.stop_proc(ollama_proc)


if __name__ == "__main__":
    raise SystemExit(main())
