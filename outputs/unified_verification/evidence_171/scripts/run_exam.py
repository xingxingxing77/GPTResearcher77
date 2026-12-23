# -*- coding: utf-8 -*-
"""计划 111/115/117 合并验收：同一套冻结考卷的开关前后运行（评测工装，不改产品）。"""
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

CONFIGS: dict[str, dict[str, str]] = {
    "A_fetch_off": {
        "FETCH_SHARING": "off",
        "PLAN_MERGED_CALL": "true",
        "ANSWER_GAP_CLOSURE": "false",
    },
    "B_plan_two_step": {
        "FETCH_SHARING": "on",
        "PLAN_MERGED_CALL": "false",
        "ANSWER_GAP_CLOSURE": "false",
    },
    "C_default_closed": {
        "FETCH_SHARING": "on",
        "PLAN_MERGED_CALL": "true",
        "ANSWER_GAP_CLOSURE": "false",
    },
    "D_closure_on": {
        "FETCH_SHARING": "on",
        "PLAN_MERGED_CALL": "true",
        "ANSWER_GAP_CLOSURE": "true",
    },
}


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
        questions.append(
            {
                "qid": str(qid),
                "query": str(text),
                "shape": str(item.get("shape") or ""),
            }
        )
    if not questions:
        raise RuntimeError("expectations 里没有有效题目")
    return questions


def _pick_six(questions: list[dict[str, Any]]) -> list[str]:
    irregular = [q["qid"] for q in questions if q["shape"] and q["shape"] != "regular"]
    regular = [q["qid"] for q in questions if q["shape"] == "regular" or not q["shape"]]
    chosen = irregular[:4] + regular[: max(0, 6 - min(4, len(irregular)))]
    if len(chosen) < 6:
        chosen = [q["qid"] for q in questions[:6]]
    return chosen[:6]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exam-dir", default=str(AUTHORING))
    parser.add_argument("--expectations", default="")
    parser.add_argument("--passes", type=int, default=2)
    parser.add_argument("--fresh", action="store_true")
    args = parser.parse_args()
    exam_dir = Path(args.exam_dir).resolve()
    exp_path = Path(args.expectations).resolve() if args.expectations else exam_dir / "expectations.json"
    exp = json.loads(exp_path.read_text(encoding="utf-8"))
    questions = _extract_questions(exp)
    model_identity = exp.get("model_identity") or exp.get("author_model") or exp.get("author") or ""
    if isinstance(model_identity, dict):
        model_identity = model_identity.get("model") or ""
    model_identity_file = exam_dir / "model_identity.json"
    if model_identity_file.is_file():
        model_identity = json.loads(model_identity_file.read_text(encoding="utf-8")).get("model") or model_identity
    if "deepseek-v4.1-flash" not in str(model_identity):
        raise SystemExit(f"出题模型不是 deepseek-v4.1-flash: {model_identity!r}")
    if not (exam_dir / "tasks.json").is_file():
        raise SystemExit(f"缺少 {exam_dir / 'tasks.json'}")
    six = _pick_six(questions)
    if len(six) < 6:
        raise SystemExit(f"不足 6 道题: {len(questions)}")

    RESULTS.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    env = c.load_env()
    base_env = c.build_env(dossier_port=c.DOSSIER_PORT, task_id=questions[0]["qid"])
    health: dict[str, Any] = {"date": datetime.now().date().isoformat(), "model": c.model_info(base_env)}
    ollama_proc = None
    dossier_proc = None
    try:
        ollama_proc = c.ensure_ollama(env, WORK)
        dossier_proc = c.start_dossier(
            env, WORK, exam_dir, c.DOSSIER_PORT, server_name="exam_server_links.py"
        )
        health.update(
            {
                "ollama": c.wait_http("http://127.0.0.1:11434/api/tags", 5),
                "dossier": c.wait_http(f"http://127.0.0.1:{c.DOSSIER_PORT}/healthz", 5),
            }
        )
        (HERE / "health_exam.json").write_text(json.dumps(health, ensure_ascii=False, indent=1), encoding="utf-8")
        if not (health["ollama"] and health["dossier"]):
            raise RuntimeError(f"health check failed: {health}")

        jobs: list[dict[str, Any]] = []
        for run in range(1, args.passes + 1):
            for q in questions:
                if q["qid"] in six:
                    jobs.append(
                        {
                            "config": "A_fetch_off",
                            "qid": q["qid"],
                            "run": run,
                            "query": q["query"],
                            "env_flags": CONFIGS["A_fetch_off"],
                        }
                    )
                for config in ("B_plan_two_step", "C_default_closed", "D_closure_on"):
                    jobs.append(
                        {
                            "config": config,
                            "qid": q["qid"],
                            "run": run,
                            "query": q["query"],
                            "env_flags": CONFIGS[config],
                        }
                    )
        manifest = {
            "plans": ["111", "115", "117"],
            "started_at": datetime.now().isoformat(timespec="seconds"),
            "model": c.model_info(base_env),
            "exam_dir": str(exam_dir),
            "expectations_sha256": hashlib.sha256(exp_path.read_bytes()).hexdigest(),
            "question_count": len(questions),
            "passes": args.passes,
            "job_count": len(jobs),
            "six_for_plan111": six,
            "configs": CONFIGS,
        }
        (HERE / "run_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
        started = time.time()
        rows = []
        for index, job in enumerate(jobs, 1):
            out_path = RESULTS / job["config"] / f"{job['qid']}_p{job['run']}.json"
            existing = None
            if out_path.is_file() and not args.fresh:
                try:
                    candidate = json.loads(out_path.read_text(encoding="utf-8"))
                    if candidate.get("ok") and int(candidate.get("report_chars") or 0) > 0:
                        existing = candidate
                except Exception:
                    existing = None
            if existing is not None:
                result = existing
            else:
                result = c.run_job(
                    job,
                    out_path=out_path,
                    work_root=WORK,
                    frozen=exam_dir,
                    dossier_port=c.DOSSIER_PORT,
                )
            row = {
                "index": index,
                "config": job["config"],
                "qid": job["qid"],
                "run": job["run"],
                "ok": result.get("ok"),
                "report_chars": result.get("report_chars"),
                "wall_seconds": result.get("wall_seconds"),
                "attempts": result.get("_attempts"),
                "error": result.get("error"),
            }
            rows.append(row)
            (HERE / "runs_index.json").write_text(
                json.dumps({"elapsed_sec": round(time.time() - started, 1), "runs": rows}, ensure_ascii=False, indent=1),
                encoding="utf-8",
            )
            print(json.dumps(row, ensure_ascii=False), flush=True)
        return 0 if all(r["ok"] for r in rows) else 1
    finally:
        c.stop_proc(dossier_proc)
        c.stop_proc(ollama_proc)


if __name__ == "__main__":
    raise SystemExit(main())
