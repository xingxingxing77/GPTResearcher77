"""计划 119：选角色解析兼容被包成 JSON 字符串的角色对象。"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from gpt_researcher.actions import agent_creator
from gpt_researcher.actions.agent_creator import handle_json_error
from gpt_researcher.tools.model_gateway import ModelOutcome

DEFAULT_ROLE = (
    "你是一名具有批判性思维的 AI 研究助理。你的唯一目标是根据给定文本撰写结构良好、客观、具有批判性且广受认可的报告。"
)
PAYLOAD = {
    "server": "金融分析师",
    "agent_role_prompt": "你是一名资深金融分析师，专注宏观数据与市场结构。",
}


@pytest.mark.asyncio
async def test_handle_json_error_accepts_normal_object():
    response = json.dumps(PAYLOAD, ensure_ascii=False)
    assert await handle_json_error(response) == (PAYLOAD["server"], PAYLOAD["agent_role_prompt"])


@pytest.mark.asyncio
async def test_handle_json_error_unwraps_one_json_string_layer():
    response = json.dumps(json.dumps(PAYLOAD, ensure_ascii=False), ensure_ascii=False)
    assert await handle_json_error(response) == (PAYLOAD["server"], PAYLOAD["agent_role_prompt"])


@pytest.mark.asyncio
async def test_handle_json_error_unwraps_two_json_string_layers():
    response = json.dumps(
        json.dumps(json.dumps(PAYLOAD, ensure_ascii=False), ensure_ascii=False),
        ensure_ascii=False,
    )
    assert await handle_json_error(response) == (PAYLOAD["server"], PAYLOAD["agent_role_prompt"])


@pytest.mark.asyncio
async def test_handle_json_error_rejects_too_many_string_layers():
    response = json.dumps(
        json.dumps(
            json.dumps(json.dumps(PAYLOAD, ensure_ascii=False), ensure_ascii=False),
            ensure_ascii=False,
        ),
        ensure_ascii=False,
    )
    assert await handle_json_error(response) == ("默认智能体", DEFAULT_ROLE)


@pytest.mark.asyncio
async def test_handle_json_error_repairs_single_quoted_object():
    response = "说明文字 {'server': '数据分析师', 'agent_role_prompt': '你是数据分析师。'} 结尾"
    assert await handle_json_error(response) == ("数据分析师", "你是数据分析师。")


@pytest.mark.asyncio
async def test_handle_json_error_uses_regex_fallback_when_repair_fails(monkeypatch):
    def boom(*args, **kwargs):
        raise ValueError("repair disabled for test")

    monkeypatch.setattr(agent_creator.json_repair, "loads", boom)
    response = '说明文字 {"server": "数据分析师", "agent_role_prompt": "你是数据分析师。"} 结尾'
    assert await handle_json_error(response) == ("数据分析师", "你是数据分析师。")


@pytest.mark.asyncio
async def test_handle_json_error_regex_fallback_rejects_missing_field(monkeypatch):
    def boom(*args, **kwargs):
        raise ValueError("repair disabled for test")

    monkeypatch.setattr(agent_creator.json_repair, "loads", boom)
    response = '说明文字 {"server": "只有名字"} 结尾'
    assert await handle_json_error(response) == ("默认智能体", DEFAULT_ROLE)


@pytest.mark.asyncio
async def test_choose_agent_accepts_json_string_wrapped_response(monkeypatch):
    class FakeGateway:
        def __init__(self, cfg, *, events=None, cost_callback=None):
            self.cfg = cfg

        async def text(self, *args, **kwargs):
            wrapped = json.dumps(json.dumps(PAYLOAD, ensure_ascii=False), ensure_ascii=False)
            return ModelOutcome(ok=True, text=wrapped)

    monkeypatch.setattr(agent_creator, "ModelGateway", FakeGateway)
    cfg = SimpleNamespace(smart_llm_model="model-x", smart_llm_provider="openai", llm_kwargs={})
    result = await agent_creator.choose_agent("测试任务", cfg)
    assert result == (PAYLOAD["server"], PAYLOAD["agent_role_prompt"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        None,
        "",
        "   ",
        "完全不是 JSON",
        "[]",
        json.dumps(["server", "role"]),
        json.dumps({"server": "只有名字"}),
        json.dumps({"agent_role_prompt": "只有角色文字"}),
        json.dumps({"server": "", "agent_role_prompt": "空名字"}),
        json.dumps({"server": "   ", "agent_role_prompt": "空白名字"}),
        json.dumps({"server": "名字", "agent_role_prompt": ""}),
        json.dumps({"server": "名字", "agent_role_prompt": "   "}),
        json.dumps({"server": 123, "agent_role_prompt": "非字符串名字"}),
        json.dumps({"server": "名字", "agent_role_prompt": ["非字符串角色"]}),
        json.dumps("普通字符串而不是对象"),
        json.dumps(json.dumps("普通字符串而不是对象")),
    ],
)
async def test_handle_json_error_rejects_invalid_and_falls_back_to_default(response):
    assert await handle_json_error(response) == ("默认智能体", DEFAULT_ROLE)


def test_auto_agent_instructions_requires_role_json_only():
    from gpt_researcher.prompts import PromptFamily

    text = PromptFamily.auto_agent_instructions()
    assert "只负责为任务选择研究智能体" in text
    assert "不要回答任务本身" in text
    assert "只输出一个 JSON 对象" in text
    assert '"server"' in text and '"agent_role_prompt"' in text
