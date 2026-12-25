# -*- coding: utf-8 -*-
"""计划 116 阶段二 A：PE02 冒烟 × 2 遍，确认选角色模型调用为 0 次（不改产品）。"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE / "scripts"))

import exam_common as c


def main() -> int:
    frozen = ROOT / "outputs" / "wm_eval_partial_v5r2" / "frozen"
    tasks = json.loads((frozen / "tasks.json").read_text(encoding="utf-8"))["tasks"]
    task = next(t for t in tasks if t["task_id"] == "PE02")
    query = str(task.get("query") or task.get("question"))
    work = HERE / "work"
    work.mkdir(parents=True, exist_ok=True)
    env = c.load_env()
    base_env = c.build_env(dossier_port=c.DOSSIER_PORT, task_id="PE02")
    ollama_proc = None
    dossier_proc = None
    rows = []
    try:
        ollama_proc = c.ensure_ollama(env, work)
        # 复用链接版资料服务：搜索只返回链接，抓取走本地 /doc 页面
        dossier_proc = c.start_dossier(
            env, work, frozen, c.DOSSIER_PORT, server_name="exam_server_links.py"
        )
        for run in (1, 2):
            out_path = HERE / f"pe02_smoke_run{run}.json"
            job = {
                "config": "role_off",
                "qid": "PE02",
                "run": run,
                "query": query,
                "env_flags": {"ROLE_SELECTION": "off"},
            }
            result = c.run_job(
                job,
                out_path=out_path,
                work_root=work,
                frozen=frozen,
                dossier_port=c.DOSSIER_PORT,
                timeout_s=900,
            )
            model_entries = (result.get("timeline") or {}).get("model", [])
            role_calls = sum(int(x.get("calls") or 0) for x in model_entries if x.get("step") == "agent.select_role")
            steps = [x.get("step") for x in (result.get("timeline") or {}).get("steps", [])]
            rows.append({
                "run": run,
                "ok": result.get("ok"),
                "report_chars": result.get("report_chars"),
                "agent": result.get("agent"),
                "role_len": len(result.get("role") or ""),
                "role_is_default_prompt": str(result.get("role") or "").startswith("你是一名具有批判性思维的 AI 研究助理"),
                "agent_select_role_calls": role_calls,
                "has_agent_selection_step": "agent.selection" in steps,
                "timeline_steps": steps,
                "wall_seconds": result.get("wall_seconds"),
                "error": result.get("error"),
            })
            print(json.dumps(rows[-1], ensure_ascii=False), flush=True)
        summary = {
            "date": datetime.now().date().isoformat(),
            "model": c.model_info(base_env),
            "runs": rows,
            "passed": all(r["ok"] and r["agent_select_role_calls"] == 0 and not r["has_agent_selection_step"] for r in rows),
        }
        (HERE / "pe02_smoke_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps({"passed": summary["passed"]}, ensure_ascii=False))
        return 0 if summary["passed"] else 1
    finally:
        c.stop_proc(dossier_proc)
        c.stop_proc(ollama_proc)


if __name__ == "__main__":
    raise SystemExit(main())
