"""计划 110 任务 4：适配器结局映射、meta last_error、回滚开关与注册表。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from gpt_researcher.config.variables.default import DEFAULT_CONFIG
from gpt_researcher.tools.adapters.search import RetrieverNotConfigured, SearchTool
from gpt_researcher.tools.contract import Caps, ToolCall, ToolStatus
from gpt_researcher.tools.executor import RunContext
from gpt_researcher.tools.registry import (
    RetrieverSpec,
    retriever_caps,
    search_retriever_names,
)


class _OutcomeRetriever:
    hits: list = [{"href": "https://a.test/1", "body": "b"}]
    last_outcome = ToolStatus.OK
    last_error = None
    init_error: Exception | None = None

    def __init__(self, query, **kwargs):
        if type(self).init_error is not None:
            raise type(self).init_error

    def search(self, max_results=None):
        return list(type(self).hits)


def _spec(cls, name="fake"):
    return RetrieverSpec(
        name=name,
        import_path=cls.__module__,
        class_name=cls.__name__,
        caps=Caps(),
    )


def _ctx():
    return RunContext(cfg=SimpleNamespace(max_search_results_per_query=5))


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    _OutcomeRetriever.hits = [{"href": "https://a.test/1", "body": "b"}]
    _OutcomeRetriever.last_outcome = ToolStatus.OK
    _OutcomeRetriever.last_error = None
    _OutcomeRetriever.init_error = None
    monkeypatch.delenv("SEARCH_OUTCOME_SIGNAL", raising=False)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "outcome,hits,expected",
    [
        (ToolStatus.OK, [{"href": "https://a.test/1"}], ToolStatus.OK),
        (ToolStatus.EMPTY, [], ToolStatus.EMPTY),
        (ToolStatus.FAILED, [], ToolStatus.FAILED),
        (ToolStatus.TIMEOUT, [], ToolStatus.TIMEOUT),
        (ToolStatus.RATE_LIMITED, [], ToolStatus.RATE_LIMITED),
    ],
)
async def test_outcome_mapping(outcome, hits, expected):
    _OutcomeRetriever.last_outcome = outcome
    _OutcomeRetriever.hits = hits
    _OutcomeRetriever.last_error = (
        None
        if outcome in (ToolStatus.OK, ToolStatus.EMPTY)
        else {"type": "HTTPError", "message": "x", "status": 500}
    )
    tool = SearchTool(_spec(_OutcomeRetriever))
    result = await tool.run(ToolCall(tool=tool.name, args={"query": "q"}), _ctx())
    assert result.status is expected
    assert result.meta["last_error"] == _OutcomeRetriever.last_error


@pytest.mark.asyncio
async def test_not_configured_exception_maps_to_not_configured():
    _OutcomeRetriever.init_error = RetrieverNotConfigured("fake", "FAKE_API_KEY")
    tool = SearchTool(_spec(_OutcomeRetriever))
    result = await tool.run(ToolCall(tool=tool.name, args={"query": "q"}), _ctx())
    assert result.status is ToolStatus.NOT_CONFIGURED
    assert result.error_type == "RetrieverNotConfigured"
    assert "FAKE_API_KEY" in result.error
    assert result.meta["config_hint"] == "FAKE_API_KEY"


@pytest.mark.asyncio
async def test_legacy_switch_ignores_outcome_but_keeps_last_error(monkeypatch):
    monkeypatch.setenv("SEARCH_OUTCOME_SIGNAL", "legacy")
    _OutcomeRetriever.hits = []
    _OutcomeRetriever.last_outcome = ToolStatus.FAILED
    _OutcomeRetriever.last_error = {"type": "HTTPError", "message": "500", "status": 500}
    tool = SearchTool(_spec(_OutcomeRetriever))
    result = await tool.run(ToolCall(tool=tool.name, args={"query": "q"}), _ctx())
    assert result.status is ToolStatus.EMPTY
    assert result.meta["last_error"] == _OutcomeRetriever.last_error


def test_outcome_signal_default_on():
    assert DEFAULT_CONFIG["SEARCH_OUTCOME_SIGNAL"] == "outcome"


def test_all_retrievers_report_outcome():
    for name in search_retriever_names():
        assert retriever_caps(name).reports_outcome is True
