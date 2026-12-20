"""计划 107 任务 2：注册表与名单合一。"""

from __future__ import annotations

import pytest

from gpt_researcher.tools.registry import (
    is_mcp_retriever,
    retriever_caps,
    retriever_class,
    retriever_name,
    search_retriever_names,
)


def test_registry_has_21_retrievers_including_bocha():
    assert len(search_retriever_names()) == 21 and "bocha" in search_retriever_names()


@pytest.mark.parametrize("name", sorted(search_retriever_names()))
def test_every_spec_imports_and_matches_factory(name):
    from gpt_researcher.actions.retriever import get_retriever

    cls = retriever_class(name)
    assert cls is not None and cls is get_retriever(name)


def test_legacy_name_lists_delegate_to_registry():
    from gpt_researcher.retrievers.utils import VALID_RETRIEVERS, get_all_retriever_names

    assert sorted(VALID_RETRIEVERS) == sorted(search_retriever_names())
    assert sorted(get_all_retriever_names()) == sorted(search_retriever_names())


def _mcp_cls():
    # 当前环境里 gpt_researcher.retrievers.mcp 包因 mcp 依赖版本报错把导出置为 None，
    # 直接从模块取真实类；注册表同样按模块路径导入。
    from gpt_researcher.retrievers.mcp.retriever import MCPRetriever

    return MCPRetriever


def test_is_mcp_retriever_by_identity():
    from gpt_researcher.retrievers import TavilySearch

    assert is_mcp_retriever(_mcp_cls()) is True and is_mcp_retriever(TavilySearch) is False


def test_caps_mark_special_cases():
    from gpt_researcher.retrievers import CustomRetriever, PubMedCentralSearch, TavilySearch

    MCPRetriever = _mcp_cls()

    assert retriever_caps(MCPRetriever).needs_run_context is True
    assert retriever_caps(MCPRetriever).rate_class == "mcp"
    assert retriever_caps(CustomRetriever).returns_full_content is True
    assert retriever_caps(PubMedCentralSearch).returns_full_content is True
    assert retriever_caps(CustomRetriever).reports_outcome is True
    assert retriever_caps(TavilySearch).reports_outcome is False
    assert retriever_caps("tavily").returns_full_content is False


def test_retriever_name_reverse_lookup():
    from gpt_researcher.retrievers import TavilySearch

    assert retriever_name(TavilySearch) == "tavily"
    assert retriever_name(type("Unknown", (), {})) == "unknown"


def test_unknown_name_returns_none():
    assert retriever_class("no_such_retriever") is None
