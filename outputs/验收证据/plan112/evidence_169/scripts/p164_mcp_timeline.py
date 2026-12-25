# -*- coding: utf-8 -*-
"""计划 112 任务 5：用假 MCP 工具抓一次时间线，确认出现 mcp.research 模型调用记录。

不连真实 MCP 服务器（工作树环境 langchain_mcp_adapters 导入失败）；以假工具单测输出代替。
"""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from pathlib import Path

from langchain_core.messages import AIMessage
from langchain_core.tools import tool

from gpt_researcher.events import EventBus
from gpt_researcher.events.bus import bind_event_bus, reset_event_bus
from gpt_researcher.events.sinks import TimelineSink
from gpt_researcher.mcp.research import MCPResearchSkill
from gpt_researcher.tools import model_gateway

HERE = Path(__file__).resolve().parent.parent


@tool
def fake_mcp_tool(query: str) -> str:
    """返回固定内容的测试工具"""
    return "工具返回的内容"


class _BoundLLM:
    def __init__(self, provider):
        self.provider = provider

    def bind_tools(self, tools, **kwargs):
        return self

    async def ainvoke(self, messages, **kwargs):
        return self.provider.next_plan()


class _FakeProvider:
    def __init__(self):
        self.tool_plans = [
            AIMessage(
                content="这是模型的分析",
                tool_calls=[{"id": "c1", "name": "fake_mcp_tool", "args": {"query": "x"}}],
            )
        ]
        self.reply = ""
        self.last_response_metadata = {}
        self.last_usage_metadata = {"input_tokens": 10, "output_tokens": 5}
        self.llm = _BoundLLM(self)

    def next_plan(self):
        if self.tool_plans:
            return self.tool_plans.pop(0)
        return AIMessage(content=self.reply, tool_calls=[])

    async def get_chat_response(self, messages, stream, websocket=None, **kwargs):
        return self.reply


async def _no_sleep(*args, **kwargs):
    return None


def _make_cfg():
    return SimpleNamespace(
        fast_llm_model="fast-model",
        fast_llm_provider="openai",
        fast_token_limit=65536,
        smart_llm_model="smart-model",
        smart_llm_provider="openai",
        smart_token_limit=65536,
        strategic_llm_model="strategic-model",
        strategic_llm_provider="openai",
        strategic_token_limit=65536,
        llm_kwargs={},
    )


async def main() -> int:
    provider = _FakeProvider()
    model_gateway.get_llm = lambda name, **kwargs: provider  # type: ignore[assignment]
    model_gateway._sleep = _no_sleep  # type: ignore[assignment]
    model_gateway.calculate_llm_cost = lambda **kwargs: 0.25  # type: ignore[assignment]

    bus = EventBus(task_id="plan112-mcp-selftest")
    sink = TimelineSink(task_id="plan112-mcp-selftest")
    bus.attach(sink)
    token = bind_event_bus(bus)
    costs: list[float] = []
    try:
        researcher = SimpleNamespace(
            cfg=_make_cfg(),
            mcp_configs=[{"name": "fake"}],
            add_costs=costs.append,
            events=bus,
            websocket=None,
            headers={},
            query_domains=[],
        )
        skill = MCPResearchSkill(researcher.cfg, researcher=researcher)
        results = await skill.conduct_research_with_tools("测试查询", [fake_mcp_tool])
    finally:
        reset_event_bus(token)

    timeline = sink.snapshot()
    out = {
        "date": "2026-12-21",
        "note": "假 MCP 工具单测输出；真实 MCP 服务器路径未测",
        "model_self_report": "deepseek-v4.1-flash",
        "results": results,
        "costs": costs,
        "timeline": timeline,
        "cost_summary": sink.cost_summary(),
    }
    (HERE / "mcp_timeline_sample.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    model_steps = [m for m in timeline.get("model", []) if m.get("step") == "mcp.research"]
    checks = {
        "mcp_research_model_record_present": bool(model_steps),
        "mcp_research_calls": model_steps[0]["calls"] if model_steps else 0,
        "mcp_research_failures": model_steps[0]["failures"] if model_steps else None,
        "cost_callback_calls": len(costs),
        "cost_min": min(costs) if costs else None,
        "results_count": len(results),
        "has_llm_analysis_source": any(str(r.get("href", "")).startswith("mcp://llm_analysis") for r in results),
        "only_tool_output": results == [{"title": "Result from fake_mcp_tool", "href": "mcp://fake_mcp_tool", "body": "工具返回的内容"}],
    }
    out["checks"] = checks
    (HERE / "mcp_timeline_sample.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps(checks, ensure_ascii=False))
    return 0 if all(
        [
            checks["mcp_research_model_record_present"],
            checks["mcp_research_calls"] == 1,
            checks["mcp_research_failures"] == 0,
            checks["cost_callback_calls"] == 1,
            checks["results_count"] == 1,
            not checks["has_llm_analysis_source"],
            checks["only_tool_output"],
        ]
    ) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
