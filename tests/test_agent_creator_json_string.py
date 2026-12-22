"""计划 119：选角色解析兼容被包成 JSON 字符串的角色对象。"""

from __future__ import annotations

import json

import pytest

from gpt_researcher.actions.agent_creator import handle_json_error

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
async def test_handle_json_error_keeps_regex_fallback_for_text_with_object():
    response = f"说明文字 {{'server': '数据分析师', 'agent_role_prompt': '你是数据分析师。'}} 结尾"
    assert await handle_json_error(response) == ("数据分析师", "你是数据分析师。")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        None,
        "",
        "完全不是 JSON",
        "[]",
        json.dumps(["server", "role"]),
        json.dumps({"server": "只有名字"}),
        json.dumps({"agent_role_prompt": "只有角色文字"}),
        json.dumps({"server": "", "agent_role_prompt": "空名字"}),
        json.dumps({"server": "名字", "agent_role_prompt": ""}),
        json.dumps("普通字符串而不是对象"),
        json.dumps(json.dumps("普通字符串而不是对象")),
    ],
)
async def test_handle_json_error_rejects_invalid_and_falls_back_to_default(response):
    assert await handle_json_error(response) == ("默认智能体", DEFAULT_ROLE)
