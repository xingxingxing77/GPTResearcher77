# -*- coding: utf-8 -*-
"""单题研究工作进程：只跑一条查询并把报告/账本/时间线落盘（评测工装，不改产品）。"""
from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any


def _ensure_root_on_path() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "gpt_researcher").is_dir() and (parent / "outputs").is_dir():
            if str(parent) not in sys.path:
                sys.path.insert(0, str(parent))
            return parent
    raise RuntimeError("cannot find repo root")


def _jsonable(value: Any) -> Any:
    if dataclasses.is_dataclass(value):
        return {k: _jsonable(v) for k, v in dataclasses.asdict(value).items()}
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    if isinstance(value, Path):
        return str(value)
    return value


async def run(args: dict[str, Any]) -> dict[str, Any]:
    from gpt_researcher import GPTResearcher
    from gpt_researcher.actions.agent_creator import handle_json_error
    from gpt_researcher.events import TimelineSink, bind_event_bus, new_event_bus, reset_event_bus
    from gpt_researcher.utils.enum import ReportSource, ReportType, Tone

    out_path = Path(args["out"])
    case_id = str(args["case_id"])
    query = str(args["query"])
    group = str(args.get("group") or "default")

    _, default_role = await handle_json_error(None)
    kwargs: dict[str, Any] = {}
    if group == "current":
        pass
    elif group == "fixed":
        kwargs["agent"] = "通用研究助理"
        kwargs["role"] = default_role
    elif group == "default":
        pass
    else:
        raise ValueError(f"unknown group: {group}")

    bus = new_event_bus(task_id=case_id)
    timeline = TimelineSink(task_id=case_id)
    bus.attach(timeline)
    token = bind_event_bus(bus)
    started = time.time()
    result: dict[str, Any] = {
        "case_id": case_id,
        "qid": args.get("qid"),
        "run": args.get("run"),
        "config": args.get("config"),
        "group": group,
        "query": query,
        "model_env": {
            "OPENCODE_MODEL": os.environ.get("OPENCODE_MODEL"),
            "OPENAI_BASE_URL": os.environ.get("OPENAI_BASE_URL"),
        },
        "env_flags": {
            "FETCH_SHARING": os.environ.get("FETCH_SHARING"),
            "PLAN_MERGED_CALL": os.environ.get("PLAN_MERGED_CALL"),
            "ANSWER_GAP_CLOSURE": os.environ.get("ANSWER_GAP_CLOSURE"),
            "ROLE_SELECTION": os.environ.get("ROLE_SELECTION"),
        },
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "ok": False,
    }
    researcher = None
    try:
        researcher = GPTResearcher(
            query=query,
            report_type=ReportType.ResearchReport.value,
            report_source=ReportSource.Web.value,
            tone=Tone.Objective,
            websocket=None,
            verbose=False,
            **kwargs,
        )
        t_research = time.time()
        await researcher.conduct_research()
        research_seconds = round(time.time() - t_research, 2)
        t_write = time.time()
        report = await researcher.write_report()
        write_seconds = round(time.time() - t_write, 2)

        rc = researcher.research_context
        state = rc.state
        facets = [_jsonable(f) for f in (state.facets or [])]
        sub_queries = [_jsonable(q) for q in (state.sub_queries or [])]
        context_value = _jsonable(rc.context_value)
        try:
            task_memory = _jsonable(rc.export_task_memory())
        except Exception as exc:  # noqa: BLE001
            task_memory = {"export_error": f"{type(exc).__name__}: {exc}"}
        try:
            fetch_stats = researcher.fetch_coordinator.stats()
        except Exception:
            fetch_stats = None
        try:
            run_ctx_budget = _jsonable(researcher.run_ctx.budget.stats())
        except Exception:
            run_ctx_budget = None
        try:
            timeline_snapshot = timeline.snapshot()
        except Exception as exc:  # noqa: BLE001
            timeline_snapshot = {"error": f"{type(exc).__name__}: {exc}"}
        try:
            cost_summary = timeline.cost_summary()
        except Exception:
            cost_summary = None

        answered = sum(1 for f in facets if f.get("answer_status") == "answered")
        missing = sum(1 for f in facets if f.get("answer_status") == "missing")
        unknown = sum(1 for f in facets if f.get("answer_status") == "unknown")
        result.update(
            {
                "ok": True,
                "role": getattr(researcher, "role", None),
                "agent": getattr(researcher, "agent", None),
                "is_default_role": getattr(researcher, "role", None) == default_role,
                "default_role_text": default_role,
                "research_seconds": research_seconds,
                "write_seconds": write_seconds,
                "wall_seconds": round(time.time() - started, 2),
                "report": report,
                "report_chars": len(report or ""),
                "research_costs": researcher.get_costs(),
                "step_costs": researcher.get_step_costs(),
                "timeline": timeline_snapshot,
                "timeline_costs": cost_summary,
                "facets": facets,
                "sub_queries": sub_queries,
                "facet_counts": {
                    "total": len(facets),
                    "answered": answered,
                    "missing": missing,
                    "unknown": unknown,
                    "evidence_covered": sum(
                        1 for f in facets if f.get("evidence_status") == "covered"
                    ),
                    "evidence_missing": sum(
                        1 for f in facets if f.get("evidence_status") == "missing"
                    ),
                },
                "plan_source": getattr(state, "plan_source", None),
                "plan_source_reason": getattr(state, "plan_source_reason", None),
                "plan_coverage_source": getattr(state, "plan_coverage_source", None),
                "plan_coverage_measured": getattr(state, "plan_coverage_measured", None),
                "plan_coverage": rc.plan_coverage,
                "answer_coverage": rc.answer_coverage,
                "answer_coverage_source": getattr(state, "answer_coverage_source", None),
                "answer_coverage_measured": getattr(state, "answer_coverage_measured", None),
                "closure_meta": _jsonable(getattr(state, "closure_meta", None)),
                "task_memory": task_memory,
                "context": context_value,
                "fetch_stats": fetch_stats,
                "budget": run_ctx_budget,
            }
        )
    except Exception as exc:  # noqa: BLE001
        result.update(
            {
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
                "wall_seconds": round(time.time() - started, 2),
            }
        )
    finally:
        try:
            bus.flush()
        except Exception:
            pass
        reset_event_bus(token)
        result["finished_at"] = datetime.now().isoformat(timespec="seconds")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return result


def main() -> int:
    _ensure_root_on_path()
    args = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    result = asyncio.run(run(args))
    print(json.dumps({
        "case_id": result.get("case_id"),
        "ok": result.get("ok"),
        "report_chars": result.get("report_chars"),
        "wall_seconds": result.get("wall_seconds"),
        "error": result.get("error"),
    }, ensure_ascii=False))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
