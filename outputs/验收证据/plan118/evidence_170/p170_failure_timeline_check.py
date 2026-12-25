# -*- coding: utf-8 -*-
"""计划 118 验收：模型调用失败时，时间线把该次调用记为失败（假模型，不花钱）。"""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class _BoomProvider:
    async def get_chat_response(self, messages, stream, websocket=None, **kwargs):
        raise RuntimeError("injected provider failure")


async def main() -> int:
    from gpt_researcher.events import TimelineSink, bind_event_bus, new_event_bus, reset_event_bus
    from gpt_researcher.tools import model_gateway
    from multi_agents.agents.utils import llms

    original = model_gateway.get_llm
    model_gateway.get_llm = lambda provider, **kwargs: _BoomProvider()
    llms.reset_gateway_for_tests()
    bus = new_event_bus(task_id="plan118-failure-timeline")
    timeline = TimelineSink(task_id="plan118-failure-timeline")
    bus.attach(timeline)
    token = bind_event_bus(bus)
    try:
        outcome = await llms.call_model(
            [{"role": "user", "content": "失败路径时间线检查"}],
            model="deepseek-v4.1-flash",
            purpose="ma.plan_sections",
        )
    finally:
        reset_event_bus(token)
        model_gateway.get_llm = original
        llms.reset_gateway_for_tests()
    snapshot = timeline.snapshot()
    entry = next((x for x in snapshot.get("model", []) if x.get("step") == "ma.plan_sections"), None)
    result = {
        "date": datetime.now().date().isoformat(),
        "review_type": "假模型检查（不花钱）",
        "outcome_ok": bool(outcome.ok),
        "outcome_reason": outcome.reason,
        "timeline_model_entry": entry,
        "passed": (not outcome.ok) and entry is not None and entry.get("calls") == 1 and entry.get("failures") == 1,
    }
    (HERE / "failure_timeline_check.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
