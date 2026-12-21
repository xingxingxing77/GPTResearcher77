"""计划 110 任务 1：21 个检索器的结局状态契约测试。

场景：正常有结果 / 接口返回空 / HTTP 500 / 超时 / HTTP 429 / 缺必填配置。
缺可选依赖的检索器显式 skip 并写明“未测”。
"""

from __future__ import annotations

import pytest

from gpt_researcher.tools.contract import ToolStatus
from gpt_researcher.tools.registry import retriever_class, search_retriever_names

from .contract_cases import CONTRACT_CASES, REQUIRES_CONFIG


SCENARIOS = ["ok", "empty", "http_500", "timeout", "http_429"]

EXPECTED = {
    "ok": ToolStatus.OK,
    "empty": ToolStatus.EMPTY,
    "http_500": ToolStatus.FAILED,
    "timeout": ToolStatus.TIMEOUT,
    "http_429": ToolStatus.RATE_LIMITED,
}


@pytest.mark.parametrize("name", sorted(search_retriever_names()))
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_retriever_reports_outcome(name, scenario):
    case = CONTRACT_CASES[name]
    reason = case.unavailable_reason()
    if reason:
        pytest.skip(f"{name} 未测：{reason}")
    with case.fake_transport(scenario), case.fake_env():
        cls = retriever_class(name)
        retriever = case.build(cls)
        hits = retriever.search(max_results=5)
    assert bool(hits) is (scenario == "ok"), f"{name}/{scenario} 返回条数不符合预期"
    assert retriever.last_outcome is EXPECTED[scenario], (
        f"{name}/{scenario} 结局状态为 {getattr(retriever, 'last_outcome', None)!r}"
    )
    assert (retriever.last_error is None) is (scenario in ("ok", "empty")), (
        f"{name}/{scenario} last_error={retriever.last_error!r}"
    )
    if scenario == "http_500":
        assert retriever.last_error["status"] == 500
    if scenario == "http_429":
        assert retriever.last_error["status"] == 429


@pytest.mark.parametrize("name", sorted(REQUIRES_CONFIG))
def test_retriever_missing_config_raises_not_configured(name):
    case = CONTRACT_CASES[name]
    reason = case.unavailable_reason()
    if reason:
        pytest.skip(f"{name} 未测：{reason}")
    from gpt_researcher.tools.adapters.search import RetrieverNotConfigured

    with case.fake_env(missing=REQUIRES_CONFIG[name]):
        with pytest.raises(RetrieverNotConfigured) as exc:
            cls = retriever_class(name)
            case.build(cls)
        assert REQUIRES_CONFIG[name] in str(exc.value)


def test_mcp_without_config_marks_not_configured():
    """MCP 没有环境变量契约：无配置时按“未配置”记，不抛异常也不改流程。"""
    case = CONTRACT_CASES["mcp"]
    with case.fake_transport("ok"), case.fake_env():
        cls = retriever_class("mcp")
        retriever = case.build(cls, configs=[])
        hits = retriever.search(max_results=5)
    assert hits == []
    assert retriever.last_outcome is ToolStatus.NOT_CONFIGURED
