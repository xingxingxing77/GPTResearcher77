
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from gpt_researcher.retrieval.multi_source import MultiSourceOrchestrator
from gpt_researcher.stages.research_conductor import ResearchConductor


class TavilySearch:
    pass


class MCPRetriever:
    pass


def _conductor(mcp_configs):
    researcher = SimpleNamespace(
        retrievers=[TavilySearch, MCPRetriever],
        mcp_configs=mcp_configs,
        mcp_strategy="fast",
        verbose=False,
        websocket=None,
        headers={},
        query_domains=[],
        cfg=SimpleNamespace(max_search_results_per_query=5),
        kwargs={},
        research_context=SimpleNamespace(
            observe_scoped=lambda sources, origin=None: [],
            recall=AsyncMock(return_value=SimpleNamespace(items=[])),
        ),
    )
    researcher.multi_source = MultiSourceOrchestrator(researcher)
    researcher.multi_source.for_sub_query = AsyncMock(return_value=[])
    conductor = ResearchConductor(researcher)
    conductor._scrape_data_by_urls = AsyncMock(return_value=[{"url": "u", "raw_content": "c"}])
    return conductor


@pytest.mark.asyncio
async def test_redundant_tavily_mcp_is_skipped():
    conductor = _conductor(
        [{"name": "tavily-mcp", "command": "npx", "args": ["-y", "tavily-mcp@0.1.2"]}]
    )

    out = await conductor._process_sub_query("topic")

    args, _ = conductor.researcher.multi_source.for_sub_query.await_args
    assert args[1] == []
    assert out == ""


@pytest.mark.asyncio
async def test_non_tavily_mcp_still_runs():
    conductor = _conductor(
        [{"name": "filesystem", "command": "npx", "args": ["@modelcontextprotocol/server-filesystem", "/tmp"]}]
    )
    conductor.researcher.multi_source.for_sub_query = AsyncMock(
        return_value=[{"content": "mcp", "url": "u", "title": "t"}]
    )

    await conductor._process_sub_query("topic")
    conductor.researcher.multi_source.for_sub_query.assert_called()
