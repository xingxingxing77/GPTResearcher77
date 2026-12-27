"""E7.2：deep research 顶层记忆与嵌套隔离测试。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from gpt_researcher.context.context_model import Origin, SourceDocument
from gpt_researcher.context.research_context import ResearchContext
from gpt_researcher.memory.episodic_memory import RecallResult, WriteResult
from gpt_researcher.stages.deep_research import (
    DeepResearchSkill,
    _collect_deep_research_urls,
)
from gpt_researcher.stages.research_conductor import ResearchConductor


class FakeMemoryManager:
    def __init__(self):
        self.recall_calls = []
        self.write_calls = []

    async def recall(self, query):
        self.recall_calls.append(query)
        return RecallResult()

    async def write_run(self, snapshot):
        self.write_calls.append(snapshot)
        return WriteResult(status="written")


class FakeConductor:
    def __init__(self):
        self._memory_docs = [object()]
        self._run_id = "run-deep"
        self.recall_called = False
        self.write_calls = []

    async def _recall_memory(self):
        self.recall_called = True

    def _prefix_memory(self, data):
        return "[MEM]\n" + data

    async def _rank_evidence_relevance(self, context_text):
        return context_text

    async def _write_episodic_memory(self, context_text, source_urls=None):
        self.write_calls.append((context_text, source_urls))


class FakeResearcher:
    def __init__(
        self,
        *,
        context=None,
        manager=None,
        conductor=None,
        sub_research=False,
    ):
        self.research_context = context or ResearchContext()
        self.episodic_memory = manager
        self.research_conductor = conductor
        self.query = "deep query"
        self.parent_query = ""
        self._memory_is_sub_research = sub_research
        self.report_type = "deep_research"
        self.report_source = "web"
        self.visited_urls = set()
        self.research_sources = []
        self.mcp_configs = None
        self.mcp_strategy = "fast"
        self.cfg = SimpleNamespace(
            deep_research_breadth=1,
            deep_research_depth=1,
            deep_research_concurrency=1,
            deep_research_max_context_tokens=0,
        )
        self.websocket = None
        self.tone = None
        self.headers = {}
        self.log_handler = None

    @property
    def context(self):
        return self.research_context.context_value

    def get_costs(self):
        return 0.0


@pytest.mark.asyncio
async def test_sub_research_marker_blocks_recall_and_write():
    context = ResearchContext()
    context.observe(
        [
            SourceDocument(
                url="https://web.example/1",
                title="网页",
                content="网页内容",
                origin=Origin.WEB,
            )
        ]
    )
    manager = FakeMemoryManager()
    conductor = ResearchConductor(
        FakeResearcher(context=context, manager=manager, sub_research=True)
    )

    assert conductor._is_top_level() is False
    await conductor._recall_memory()
    conductor._run_id = "run-sub"
    await conductor._write_episodic_memory("ctx")

    assert manager.recall_calls == []
    assert manager.write_calls == []
    assert conductor._memory_docs == []


@pytest.mark.asyncio
async def test_explicit_source_urls_override_ledger():
    context = ResearchContext()
    context.observe(
        [
            SourceDocument(
                url="https://ledger.example/1",
                title="账本来源",
                content="内容",
                origin=Origin.WEB,
            )
        ]
    )
    manager = FakeMemoryManager()
    conductor = ResearchConductor(
        FakeResearcher(context=context, manager=manager)
    )
    conductor._run_id = "run-1"

    await conductor._write_episodic_memory(
        "ctx",
        source_urls=[
            "https://explicit.example/1",
            "https://explicit.example/1",
            "https://explicit.example/2",
        ],
    )

    snapshot = manager.write_calls[0]
    assert snapshot.source_urls == [
        "https://explicit.example/1",
        "https://explicit.example/2",
    ]


def test_collect_deep_research_urls_dedupes_and_prioritizes_sources():
    urls = _collect_deep_research_urls(
        [
            {"url": "https://a.example/1"},
            {"href": "https://b.example/1"},
            {"url": "https://a.example/1"},
            "https://c.example/1",
        ],
        {"https://c.example/1", "https://d.example/1", ""},
    )

    assert urls == [
        "https://a.example/1",
        "https://b.example/1",
        "https://c.example/1",
        "https://d.example/1",
    ]


@pytest.mark.asyncio
async def test_deep_research_run_recalls_prefixes_and_writes():
    conductor = FakeConductor()
    researcher = FakeResearcher(conductor=conductor)
    skill = DeepResearchSkill(researcher)

    async def fake_plan(query):
        return []

    async def fake_deep(query, breadth, depth, on_progress):
        return {
            "context": ["ctx"],
            "sources": [{"url": "https://deep.example/1"}],
        }

    skill.generate_research_plan = fake_plan
    skill.deep_research = fake_deep

    result = await skill.run()

    assert conductor.recall_called is True
    assert conductor.write_calls
    context_text, source_urls = conductor.write_calls[0]
    assert context_text == "ctx"
    assert "https://deep.example/1" in source_urls
    assert result.startswith("[MEM]")


@pytest.mark.asyncio
async def test_nested_researcher_is_marked_as_sub_research(monkeypatch):
    class FakeNestedResearcher:
        instances = []

        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.visited_urls = set()
            self.research_sources = []
            self._memory_is_sub_research = False
            self.conducted = False
            FakeNestedResearcher.instances.append(self)

        async def conduct_research(self):
            self.conducted = True
            return "nested context"

    monkeypatch.setattr("gpt_researcher.GPTResearcher", FakeNestedResearcher)
    conductor = FakeConductor()
    researcher = FakeResearcher(conductor=conductor)
    skill = DeepResearchSkill(researcher)

    async def fake_queries(query, num_queries=1):
        return [{"query": "nested query", "researchGoal": "goal"}]

    async def fake_process(**kwargs):
        return {
            "followUpQuestions": [],
            "learnings": ["learning"],
            "citations": {},
        }

    skill.generate_search_queries = fake_queries
    skill.process_research_results = fake_process

    result = await skill.deep_research(query="q", breadth=1, depth=1)

    nested = FakeNestedResearcher.instances[0]
    assert nested._memory_is_sub_research is True
    assert nested.conducted is True
    assert result["context"]
