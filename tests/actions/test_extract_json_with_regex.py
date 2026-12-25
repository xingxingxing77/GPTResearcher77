"""extract_json_with_regex（智能体 JSON 恢复）的回归测试。

该辅助函数过去使用非贪婪的 ``{.*?}``，会在第一个 ``}`` 处停止。
这样会截断包含多个键、或字符串值中含 ``}`` 的 JSON 对象
（例如 agent_role_prompt 里提到 "{markets}"），产生 json.loads
无法解析的非法片段。贪婪的 ``{.*}`` 会一直匹配到最后一个 ``}``，
从而捕获完整对象。
"""

import json

from gpt_researcher.actions.agent_creator import extract_json_with_regex


def test_multi_key_object_not_truncated():
    response = 'prefix {"server": "A", "agent_role_prompt": "B"} suffix'
    extracted = extract_json_with_regex(response)
    assert json.loads(extracted) == {"server": "A", "agent_role_prompt": "B"}


def test_brace_inside_string_value_preserved():
    response = (
        'Here is the agent: '
        '{"server": "Finance", "agent_role_prompt": "analyze {markets} data"} done'
    )
    extracted = extract_json_with_regex(response)
    parsed = json.loads(extracted)
    assert parsed["server"] == "Finance"
    assert parsed["agent_role_prompt"] == "analyze {markets} data"


def test_none_input_returns_none():
    assert extract_json_with_regex(None) is None


def test_no_json_returns_none():
    assert extract_json_with_regex("no object here") is None
