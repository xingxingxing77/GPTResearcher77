"""M1 兼容桥测试（契约 C7）：构造参数 context= 与 setter 弃用告警。

GPTResearcher.__init__ 会构造真实 Memory（OpenAIEmbeddings 在构造期校验凭据），
本文件只验证 context 桥，因此注入哑 key 规避网络依赖。
"""

import pytest


@pytest.fixture(autouse=True)
def _dummy_openai_key(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-dummy")


@pytest.mark.asyncio
async def test_constructor_context_argument_still_works():
    from gpt_researcher import GPTResearcher

    researcher = GPTResearcher(
        query="q",
        agent="研究员",
        role="角色",
        verbose=False,
        websocket=None,
        context=["预置条目"],
    )
    assert researcher.context == ["预置条目"]
    assert isinstance(researcher.research_context.context_value, list)


@pytest.mark.asyncio
async def test_constructor_context_str_roundtrip():
    from gpt_researcher import GPTResearcher

    researcher = GPTResearcher(
        query="q",
        agent="研究员",
        role="角色",
        verbose=False,
        websocket=None,
        context="预置文本",
    )
    assert researcher.context == "预置文本"


def test_setter_emits_deprecation_warning_and_routes_to_ledger():
    from gpt_researcher import GPTResearcher

    researcher = GPTResearcher(
        query="q", agent="研究员", role="角色", verbose=False, websocket=None
    )
    with pytest.warns(DeprecationWarning):
        researcher.context = "外部赋值"
    assert researcher.context == "外部赋值"
    assert researcher.research_context.context_value == "外部赋值"


def test_default_context_is_empty_list():
    from gpt_researcher import GPTResearcher

    researcher = GPTResearcher(
        query="q", agent="研究员", role="角色", verbose=False, websocket=None
    )
    assert researcher.context == []
    assert researcher.get_research_context() == []
