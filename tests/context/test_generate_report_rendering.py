"""M4 集成：generate_report 的 prompt 消费渲染后的证据区（隔离标签 + 声明）。"""

import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gpt_researcher.actions.report_generation import generate_report
from gpt_researcher.context.renderer import CONTEXT_DATA_DECLARATION
from gpt_researcher.utils.enum import Tone


class _Cfg:
    smart_llm_model = "test-model"
    smart_llm_provider = "openai"
    smart_token_limit = 4000
    llm_kwargs = {}
    report_format = "APA"
    total_words = 800
    language = "chinese"


@pytest.mark.asyncio
async def test_generate_report_prompt_contains_isolation_and_declaration(monkeypatch):
    captured = {}

    class _Provider:
        async def get_chat_response(self, messages, stream, websocket=None, **kwargs):
            captured["messages"] = messages
            return "# 报告\n\n引用 [1]"

    monkeypatch.setattr(
        "gpt_researcher.tools.model_gateway.get_llm",
        lambda provider, **kwargs: _Provider(),
    )

    context_text = (
        "来源：https://src.example/\n标题：来源一\n内容：研究材料正文\n"
    )
    report = await generate_report(
        query="测试查询",
        context=context_text,
        agent_role_prompt="研究员角色",
        report_type="research_report",
        tone=Tone.Objective,
        report_source="web",
        websocket=None,
        cfg=_Cfg(),
    )

    assert report.startswith("# 报告")
    assert "## References" in report
    messages = captured["messages"]
    system_content = messages[0]["content"]
    user_content = messages[1]["content"]
    # 声明进 system（契约 C23）
    assert CONTEXT_DATA_DECLARATION in system_content
    # 证据区带隔离标签与引用编号
    assert "<retrieved_context" in user_content
    assert "</retrieved_context>" in user_content
    assert "[1]" in user_content
    assert "来源：https://src.example/" in user_content


@pytest.mark.asyncio
async def test_generate_report_fallback_retry_keeps_declaration(monkeypatch):
    """首次调用失败后的重试分支同样携带声明。"""
    calls = []

    async def _no_sleep(*args, **kwargs):
        return None

    class _FlakyProvider:
        async def get_chat_response(self, messages, stream, websocket=None, **kwargs):
            calls.append(messages)
            if len(calls) == 1:
                raise RuntimeError("首次失败")
            return "# 报告"

    monkeypatch.setattr(
        "gpt_researcher.tools.model_gateway.get_llm",
        lambda provider, **kwargs: _FlakyProvider(),
    )
    monkeypatch.setattr("gpt_researcher.tools.model_gateway._sleep", _no_sleep)

    await generate_report(
        query="q",
        context="来源：u\n标题：t\n内容：c\n",
        agent_role_prompt="角色",
        report_type="research_report",
        tone=Tone.Objective,
        report_source="web",
        websocket=None,
        cfg=_Cfg(),
    )

    assert len(calls) == 2
    assert CONTEXT_DATA_DECLARATION in calls[1][0]["content"]


@pytest.mark.asyncio
async def test_generate_report_emits_render_metrics_to_task_handler(monkeypatch):
    from gpt_researcher.utils.logging_config import (
        reset_task_json_handler,
        set_task_json_handler,
    )

    class _Handler:
        def __init__(self):
            self.events = []

        def log_event(self, name, data):
            self.events.append((name, data))

    handler = _Handler()

    class _Provider:
        async def get_chat_response(self, messages, stream, websocket=None, **kwargs):
            return "# 报告\n\n引用 [1]"

    monkeypatch.setattr(
        "gpt_researcher.tools.model_gateway.get_llm",
        lambda provider, **kwargs: _Provider(),
    )
    token = set_task_json_handler(handler)
    try:
        await generate_report(
            query="测试查询",
            context="来源：https://src.example/\n标题：来源一\n内容：正文\n",
            agent_role_prompt="研究员角色",
            report_type="research_report",
            tone=Tone.Objective,
            report_source="web",
            websocket=None,
            cfg=_Cfg(),
        )
    finally:
        reset_task_json_handler(token)

    events = [data for name, data in handler.events if name == "context.render"]
    assert len(events) == 1
    assert events[0]["purpose"] == "report"
    assert events[0]["entries"] == 1
    assert events[0]["tokens_used"] > 0
    assert events[0]["dropped"] == 0
    assert events[0]["truncated"] is False


@pytest.mark.asyncio
async def test_generate_report_appends_numbered_references(monkeypatch):
    class _Provider:
        async def get_chat_response(self, messages, stream, websocket=None, **kwargs):
            return "# 报告\n\n正文引用 [1]。\n"

    monkeypatch.setattr(
        "gpt_researcher.tools.model_gateway.get_llm",
        lambda provider, **kwargs: _Provider(),
    )

    report = await generate_report(
        query="测试查询",
        context="来源：https://src.example/\n标题：来源一\n内容：正文\n",
        agent_role_prompt="研究员角色",
        report_type="research_report",
        tone=Tone.Objective,
        report_source="web",
        websocket=None,
        cfg=_Cfg(),
    )

    assert "正文引用 [1]。" in report
    assert "## References" in report
    assert "[1] 来源一 - https://src.example/" in report


@pytest.mark.asyncio
async def test_generate_report_does_not_list_memory_background_in_references(monkeypatch):
    """背景区（长期记忆旧摘要）不进 References，也不占 [n] 编号（2026-12-27）。"""
    captured = {}

    class _Provider:
        async def get_chat_response(self, messages, stream, websocket=None, **kwargs):
            captured["messages"] = messages
            return "# 报告\n\n正文只引用本轮来源 [1]，旧摘要只作背景提及。\n"

    monkeypatch.setattr(
        "gpt_researcher.tools.model_gateway.get_llm",
        lambda provider, **kwargs: _Provider(),
    )

    context_text = (
        "<background_context>\n"
        "来源：https://example.invalid/old-summary\n"
        "标题：[记忆] 旧研究摘要\n内容：旧摘要里的历史线索\n"
        "</background_context>\n\n"
        "来源：http://127.0.0.1:8790/doc/E1\n标题：本轮资料\n内容：本轮证据正文\n"
    )
    report = await generate_report(
        query="测试查询",
        context=context_text,
        agent_role_prompt="研究员角色",
        report_type="research_report",
        tone=Tone.Objective,
        report_source="web",
        websocket=None,
        cfg=_Cfg(),
    )

    assert "## References" in report
    assert "[1] 本轮资料 - http://127.0.0.1:8790/doc/E1" in report
    assert "example.invalid/old-summary" not in report
    user_content = captured["messages"][1]["content"]
    assert "<background_context" in user_content
    # 证据区从 1 开始编号，旧摘要不进编号
    assert "[1] 来源：http://127.0.0.1:8790/doc/E1" in user_content
    assert "[1] 来源：https://example.invalid/old-summary" not in user_content
