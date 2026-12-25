# -*- coding: utf-8 -*-
"""plan/82 方向门：第 6 版卷 14 篇存档报告，旧逻辑 2 遍 + 新逻辑 2 遍。

旧逻辑从提交 f2b6781 的 writer.py 读出来加载（不重跑整条流程，不重新写报告）；
新逻辑用当前工作树的 writer.py。每遍都从同一份存档报告和同一份存档方面清单出发，
模型用用户 2026-12-13 提供的 GLM 接口（同批同模型）。
只记录计数和状态，不打印、不落盘题面或报告原文。

用法（密钥只在环境变量里）：
    PLAN82_LLM_API_KEY=... .venv/Scripts/python.exe p126_a_replay_gate.py
产物：replay_gate.json
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
HERE = Path(__file__).resolve().parent
E125 = ROOT / "outputs" / "plan81" / "evidence_125"
WORK = E125 / "work" / "p81_v6_glm"
FROZEN = ROOT / "outputs" / "wm_eval_split_v6" / "frozen"
OLD_WRITER_PATH = HERE / "old_writer_f2b6781.py"
BASE_URL = "https://open.bigmodel.cn/api/coding/paas/v4"
MODEL = "glm-5.3-flash"
DECL_HEADINGS = ("## 未覆盖/未完成方面", "## 需要确认的信息")
TASKS = [f"PG{i:02d}" for i in range(1, 15)]


def report_body(text: str) -> str:
    cut = min([i for i in (text.find(h) for h in DECL_HEADINGS) if i >= 0], default=-1)
    return (text[:cut] if cut >= 0 else text).rstrip()


def load_old_writer():
    source = subprocess.run(
        ["git", "-C", str(ROOT), "show", "f2b6781:gpt_researcher/stages/writer.py"],
        capture_output=True, encoding="utf-8", check=True,
    ).stdout
    OLD_WRITER_PATH.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("gpt_researcher.stages.writer_old", OLD_WRITER_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def load_inputs():
    tasks = json.loads((FROZEN / "tasks.json").read_text(encoding="utf-8"))["tasks"]
    mapping = json.loads((E125 / "mapping" / "p81_v6_glm.json").read_text(encoding="utf-8"))
    ratings = json.loads((E125 / "pipeline_eval" / "p81_v6_glm" / "evaluator_results.json").read_text(encoding="utf-8"))
    mapping = mapping.get("consensus") or mapping["summary"]["consensus"]
    ratings = ratings.get("consensus") or ratings["summary"]["consensus"]
    units = []
    for task in tasks:
        tid = task["task_id"]
        unit = WORK / f"P81V6GLM_{tid}_on"
        meta = json.loads((unit / "meta.json").read_text(encoding="utf-8"))
        facets = [f.get("text", "") for f in (meta.get("task_state") or {}).get("facets") or []]
        units.append({
            "task_id": tid,
            "query": meta["query"],
            "facets": facets,
            "body": report_body((unit / "report.md").read_text(encoding="utf-8")),
            "subqs": [sub["subq_id"] for sub in task["sub_questions"]],
        })
    return units, mapping, ratings


async def ask(prompt: str) -> str:
    key = os.environ["PLAN82_LLM_API_KEY"]
    async with httpx.AsyncClient(timeout=900, trust_env=False) as client:
        response = await client.post(
            BASE_URL + "/chat/completions",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={"model": MODEL, "messages": [{"role": "user", "content": prompt}],
                  "temperature": 0.2, "max_tokens": 65536},
        )
    response.raise_for_status()
    return str(response.json()["choices"][0]["message"].get("content") or "")


async def run_pass(writer_mod, units, mapping, ratings, label: str) -> dict:
    started = time.time()
    per_task = []
    total = {"unknown": 0, "partial": 0, "partial_named": 0, "answered": 0, "missing": 0,
             "aborted": 0, "overclaim": 0, "retry_attempted": 0}
    for unit in units:
        statuses, meta = await writer_mod.check_answer_coverage_llm(
            unit["query"], unit["facets"], unit["body"], ask
        )
        if statuses is None:
            per_task.append({"task_id": unit["task_id"], "aborted": meta.get("error")})
            total["aborted"] += 1
            continue
        slots = meta.get("slots") or [[] for _ in statuses]
        uncovered = meta.get("uncovered_segments") or [[] for _ in statuses]
        retry = meta.get("retry") or {}
        if retry.get("attempted"):
            total["retry_attempted"] += 1
        unknown = sum(1 for status in statuses if status == "unknown")
        answered = sum(1 for status in statuses if status == "answered")
        missing = sum(1 for status in statuses if status == "missing")
        partial = 0
        partial_named = 0
        for index, status in enumerate(statuses):
            if status != "answered":
                continue
            has_gap = bool(uncovered[index]) or any(
                slot.get("state") in ("unmet", "unknown") for slot in slots[index]
            )
            if has_gap:
                partial += 1
                if uncovered[index] or any(slot.get("state") in ("unmet", "unknown") and str(slot.get("slot") or "").strip() for slot in slots[index]):
                    partial_named += 1
        overclaim = 0
        for subq in unit["subqs"]:
            key = f"{unit['task_id']}|{subq}"
            if ratings.get(key) is not False:
                continue
            indexes = [i for i in (mapping.get(key) or []) if isinstance(i, int) and 0 <= i < len(statuses)]
            if indexes and all(statuses[i] == "answered" for i in indexes) and all(
                not uncovered[i] and not any(slot.get("state") in ("unmet", "unknown") for slot in slots[i])
                for i in indexes
            ):
                overclaim += 1
        total["unknown"] += unknown
        total["partial"] += partial
        total["partial_named"] += partial_named
        total["answered"] += answered
        total["missing"] += missing
        total["overclaim"] += overclaim
        per_task.append({
            "task_id": unit["task_id"],
            "unknown": unknown,
            "partial": partial,
            "partial_named": partial_named,
            "answered": answered,
            "missing": missing,
            "retry": retry,
        })
    return {"label": label, "seconds": round(time.time() - started, 1), "totals": total, "per_task": per_task}


async def main() -> int:
    units, mapping, ratings = load_inputs()
    old_writer = load_old_writer()
    new_writer = importlib.import_module("gpt_researcher.stages.writer")
    passes = []
    for index in (1, 2):
        passes.append(await run_pass(old_writer, units, mapping, ratings, f"old_{index}"))
        print(json.dumps({"pass": f"old_{index}", "totals": passes[-1]["totals"], "seconds": passes[-1]["seconds"]}, ensure_ascii=False), flush=True)
    for index in (1, 2):
        passes.append(await run_pass(new_writer, units, mapping, ratings, f"new_{index}"))
        print(json.dumps({"pass": f"new_{index}", "totals": passes[-1]["totals"], "seconds": passes[-1]["seconds"]}, ensure_ascii=False), flush=True)

    new_passes = [row for row in passes if row["label"].startswith("new_")]
    checks = {
        "new_unknown_at_most_2_both": all(row["totals"]["unknown"] <= 2 for row in new_passes),
        "new_partial_all_named_both": all(row["totals"]["partial"] == row["totals"]["partial_named"] for row in new_passes),
        "new_overclaim_zero_both": all(row["totals"]["overclaim"] == 0 for row in new_passes),
        "new_no_aborted_both": all(row["totals"]["aborted"] == 0 for row in new_passes),
    }
    result = {
        "step": "plan82_direction_gate_replay",
        "model": MODEL,
        "base_url": BASE_URL,
        "exam": "第六版卷存档报告（不重跑）",
        "tasks": len(units),
        "facets": sum(len(unit["facets"]) for unit in units),
        "old_baseline_unknown": [row["totals"]["unknown"] for row in passes if row["label"].startswith("old_")],
        "checks": checks,
        "pass": all(checks.values()),
        "passes": passes,
    }
    (HERE / "replay_gate.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({key: result[key] for key in ("model", "tasks", "facets", "old_baseline_unknown", "checks", "pass")}, ensure_ascii=False, indent=1))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
