# -*- coding: utf-8 -*-
"""plan/81 方向门第一步：旧第五版卷 12 个任务，只跑“把大问题拆成小问”这一步（不检索、不写报告）。

每个任务用报告 120 存档里当时的查询原文和已生成的子查询
（outputs/plan80/evidence_123/work/p80a/P80A_<题号>_on/meta.json 的 query 和 plan），
调用产品里现成的 ResearchConductor._check_plan_coverage。
环境、模型身份守卫沿用报告 120 的做法：三个模型都是 openai:deepseek-v4.1-flash，
思考强度 low；守卫核对每次请求的模型、思考强度和实际返回的模型。
每个任务存：发给模型的提示词、模型的原始返回、拆出的小问、补充查询、产品记的账、花费。

补跑（计划 81 第 4.3 节）：拆小问走了备用做法（超时或返回格式不对）的任务自动补跑一次，两次都留；
补跑正常的按补跑结果记。累计花费到 --cap 就不再开新任务。

汇总只从存档的结果文件算：--summary-only 不调用模型，只重建 plan_summary.json。
（2026-12-12 第一次跑完 12 个任务后，汇总那一步因为一个字段名写错出了错；模型结果都在，
改脚本后用 --summary-only 补出汇总，没有重复调用模型。）

终端只打印题号、计数和来源，不打印小问文字。

用法：
    .venv/Scripts/python.exe p125_b_plan_only.py [--cap 0.8]
    .venv/Scripts/python.exe p125_b_plan_only.py --summary-only
产物：direction_gate/plan/<题号>.json、direction_gate/plan_summary.json
返回码：0 跑完；1 有任务补跑后仍走备用做法或有任务丢弃了小问；2 守卫发现模型不对。
"""
from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
P130 = ROOT / "outputs" / "memory_eval_v4" / "scripts" / "p130_c_wm_runner.py"
P150E = ROOT / "outputs" / "plan80" / "evidence_123" / "p150_e_runner_p80.py"
WORK120 = ROOT / "outputs" / "plan80" / "evidence_123" / "work" / "p80a"
OUT = Path(__file__).resolve().parent / "direction_gate"
MODEL = "deepseek-v4.1-flash"
TASKS = [f"PE{i:02d}" for i in range(1, 13)]
FACET_FIELDS = ("facet_id", "text", "keywords", "status", "covered_by", "reason")


def load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=True).stdout.strip()


def stored_input(task: str) -> tuple[str, list[str], str]:
    path = WORK120 / f"P80A_{task}_on" / "meta.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    return (
        meta["query"],
        list(meta.get("plan") or []),
        meta.get("task_state", {}).get("plan_coverage_source") or "",
    )


async def run_unit(task: str, attempt: int, p130, records: list, head: str) -> dict:
    query, planned, baseline_source = stored_input(task)
    p130.load_env(task, working_memory=True)

    from gpt_researcher.agent import GPTResearcher
    import gpt_researcher.stages.researcher as rs

    guard_start = len(records)
    calls: list[dict] = []
    costs: list[float] = []
    original_create = rs.create_chat_completion

    async def capturing_create_chat_completion(**kwargs):
        response = await original_create(**kwargs)
        calls.append(
            {
                "prompt": kwargs["messages"][0]["content"],
                "response": response,
                "max_tokens": kwargs.get("max_tokens"),
                "reasoning_effort": (kwargs.get("llm_kwargs") or {}).get("reasoning_effort"),
            }
        )
        return response

    rs.create_chat_completion = capturing_create_chat_completion
    try:
        researcher = GPTResearcher(query=query)
        original_add = researcher.add_costs

        def add_costs(cost: float) -> None:
            costs.append(cost)
            original_add(cost)

        researcher.add_costs = add_costs
        facets, supplements, meta = await researcher.research_conductor._check_plan_coverage(query, planned)
    finally:
        rs.create_chat_completion = original_create

    return {
        "task": task,
        "attempt": attempt,
        "query": query,
        "planned_sub_queries": planned,
        "baseline_plan_coverage_source": baseline_source,
        "facets": [{name: getattr(facet, name) for name in FACET_FIELDS} for facet in facets],
        "supplements": supplements,
        "meta": meta,
        "cost_usd": round(sum(costs), 6),
        "cost_events": len(costs),
        "llm_calls": calls,
        "guard": records[guard_start:],
        "product_commit": head,
    }


def unit_ok(unit: dict) -> bool:
    return unit["meta"].get("source") == "llm" and not unit["meta"].get("dropped_facets")


def load_units(tasks: list[str]) -> dict[str, dict]:
    """从存档读每个任务的结果。补跑过的任务，文件里 history 带着前几次的结果。"""
    units: dict[str, dict] = {}
    for task in tasks:
        path = OUT / "plan" / f"{task}.json"
        if path.is_file():
            units[task] = json.loads(path.read_text(encoding="utf-8"))
    return units


def build_summary(
    tasks: list[str], units: dict[str, dict], head: str, dirty_all: str, cap: float, wall: float, mode: str
) -> dict:
    """汇总只从存档的结果文件算，所以重建汇总不需要再调用模型。"""
    records = [row for unit in units.values() for row in unit.get("guard") or []]
    totals_spend = sum(
        row.get("cost_usd") or 0
        for unit in units.values()
        for row in [unit, *(unit.get("history") or [])]
    )
    return {
        "step": "plan81_direction_gate_plan_only",
        "mode": mode,
        "product_commit": head,
        "working_tree_dirty": bool(dirty_all),
        "model": MODEL,
        "reasoning_effort": "low",
        "tasks": tasks,
        "cap_usd": cap,
        "spend_usd": round(totals_spend, 6),
        "wall_seconds": round(wall, 1),
        "units": {
            task: {
                "attempts": 1 + len(units[task].get("history") or []) if task in units else 0,
                "source": units[task]["meta"].get("source") if task in units else None,
                "seconds": units[task]["meta"].get("seconds") if task in units else None,
                "facet_count": len(units[task]["facets"]) if task in units else None,
                "supplement_count": len(units[task]["supplements"]) if task in units else None,
                "dropped_facets": units[task]["meta"].get("dropped_facets") if task in units else None,
                "backfill_reasons": units[task]["meta"].get("backfill_reasons") if task in units else None,
                "cost_usd": units[task]["cost_usd"] if task in units else None,
            }
            for task in tasks
        },
        "totals": {
            "facets": sum(len(unit["facets"]) for unit in units.values()),
            "dropped_facets": sum(unit["meta"].get("dropped_facets") or 0 for unit in units.values()),
            "fallback_after_retry": sorted(task for task in tasks if task not in units or not unit_ok(units[task])),
        },
        "guard": {
            "provider_records": len(records),
            "all_requests_designated_model_and_low": bool(records)
            and all(row["model_requested"] == MODEL and row["reasoning_effort_requested"] == "low" for row in records),
            "all_models_match": bool(records)
            and all(row["models_returned"] and all(m == MODEL for m in row["models_returned"]) for row in records),
            "records": records,
        },
    }


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--summary-only", action="store_true", help="只从存档重建汇总，不调用模型")
    parser.add_argument("--cap", type=float, default=0.8, help="这一步的花费上限（美元）")
    parser.add_argument("--tasks", default="", help="只跑这些题号，逗号分隔；默认 12 个全跑")
    args = parser.parse_args()

    if git("status", "--porcelain", "--", "gpt_researcher", "tests"):
        raise SystemExit("产品代码或测试有未提交改动：先提交再跑")
    head = git("rev-parse", "HEAD")
    dirty_all = git("status", "--porcelain")

    tasks = [task.strip() for task in args.tasks.split(",") if task.strip()] or TASKS
    plan_dir = OUT / "plan"
    plan_dir.mkdir(parents=True, exist_ok=True)
    started = time.time()
    spend = 0.0

    if not args.summary_only:
        p130 = load_module(P130, "p130_c_wm_runner_v5")
        p150e = load_module(P150E, "p150_e_runner_p80")
        original_overrides = p130._llm_env_overrides

        def low_overrides(task_id: str) -> dict:
            values = original_overrides(task_id)
            llm_kwargs = json.loads(values.get("LLM_KWARGS") or "{}")
            llm_kwargs["reasoning_effort"] = "low"
            values["LLM_KWARGS"] = json.dumps(llm_kwargs, ensure_ascii=False)
            values["REASONING_EFFORT"] = "low"
            return values

        p130._llm_env_overrides = low_overrides
        records = p150e.install_runtime_guard()

        for attempt in (1, 2):
            units = load_units(tasks)
            todo = [task for task in tasks if task not in units or not unit_ok(units[task])]
            if attempt == 2:
                todo = [task for task in todo if task in units]
            for task in todo:
                if spend >= args.cap:
                    print(
                        json.dumps({"task": task, "attempt": attempt, "skipped": "cap_reached", "spend": spend}, ensure_ascii=False),
                        flush=True,
                    )
                    continue
                unit = await run_unit(task, attempt, p130, records, head)
                spend += unit["cost_usd"]
                path = plan_dir / f"{task}.json"
                previous = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
                history = [*(previous or {}).get("history", []), previous] if previous else []
                for old in history:
                    old.pop("history", None)
                path.write_text(
                    json.dumps({**unit, "history": history}, ensure_ascii=False, indent=1), encoding="utf-8"
                )
                print(
                    json.dumps(
                        {
                            "task": task,
                            "attempt": attempt,
                            "source": unit["meta"].get("source"),
                            "seconds": unit["meta"].get("seconds"),
                            "facets": len(unit["facets"]),
                            "supplements": len(unit["supplements"]),
                            "dropped": unit["meta"].get("dropped_facets"),
                            "error": unit["meta"].get("error"),
                            "cost_usd": unit["cost_usd"],
                            "spend": round(spend, 6),
                        },
                        ensure_ascii=False,
                    ),
                    flush=True,
                )

    summary = build_summary(
        tasks, load_units(tasks), head, dirty_all, args.cap, time.time() - started, "summary_only" if args.summary_only else "run"
    )
    (OUT / "plan_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    shown = dict(summary)
    shown.pop("units")
    shown["guard"] = {key: value for key, value in summary["guard"].items() if key != "records"}
    print(json.dumps(shown, ensure_ascii=False, indent=1), flush=True)
    if not summary["guard"]["all_requests_designated_model_and_low"] or not summary["guard"]["all_models_match"]:
        return 2
    return 0 if not summary["totals"]["fallback_after_retry"] and summary["totals"]["dropped_facets"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
