"""E4：情景记忆接线、注入与边界测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

from gpt_researcher.context.context_model import Origin, Purpose, SourceDocument
from gpt_researcher.context.research_context import ResearchContext
from gpt_researcher.memory.episodic_memory import RecallResult, WriteResult
from gpt_researcher.stages.research_conductor import ResearchConductor


class FakeMemoryManager:
    def __init__(self, documents=None):
        self.documents = list(documents or [])
        self.recall_calls: list[str] = []
        self.write_calls: list = []

    async def recall(self, query):
        self.recall_calls.append(query)
        return RecallResult(documents=list(self.documents))

    async def write_run(self, snapshot):
        self.write_calls.append(snapshot)
        return WriteResult(status="written", memory_id="m", summary="s")


class ExplodingManager:
    async def recall(self, query):
        raise RuntimeError("recall down")

    async def write_run(self, snapshot):
        raise RuntimeError("write down")


class FakeJsonHandler:
    def __init__(self):
        self.events = []

    def log_event(self, event, payload):
        self.events.append((event, payload))


class FakeResearcher:
    def __init__(self, *, context=None, manager=None, parent_query=""):
        self.research_context = context or ResearchContext()
        self.episodic_memory = manager
        self.query = "研究查询"
        self.parent_query = parent_query
        self.report_type = "research_report"
        self.report_source = "web"
        self.verbose = False
        self.websocket = None


def memory_doc(url="https://memory.example/1") -> SourceDocument:
    return SourceDocument(
        url=url,
        title="[记忆] 旧研究",
        content="旧摘要内容",
        origin=Origin.MEMORY,
    )


def web_doc(url="https://web.example/1") -> SourceDocument:
    return SourceDocument(
        url=url,
        title="网页",
        content="网页内容",
        origin=Origin.WEB,
    )


@pytest.fixture(autouse=True)
def _memory_env(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-dummy")
    monkeypatch.setenv("EMBEDDING", "openai:text-embedding-3-small")
    monkeypatch.setenv("MEMORY_DB_PATH", str(tmp_path / "memory.sqlite3"))
    monkeypatch.setenv("MEMORY_SCOPE", "test-scope")


@pytest.mark.asyncio
async def test_recall_excludes_memory_for_sub_query():
    context = ResearchContext()
    context.observe([web_doc(), memory_doc()])

    sub_query = await context.recall("q", purpose=Purpose.SUB_QUERY)
    report = await context.recall("q", purpose=Purpose.REPORT)

    assert [document.url for document in sub_query.items] == [
        "https://web.example/1"
    ]
    assert {document.url for document in report.items} == {
        "https://web.example/1",
        "https://memory.example/1",
    }


@pytest.mark.asyncio
async def test_recall_memory_observes_and_sets_docs():
    context = ResearchContext()
    manager = FakeMemoryManager([memory_doc()])
    conductor = ResearchConductor(
        FakeResearcher(context=context, manager=manager)
    )

    await conductor._recall_memory()

    assert manager.recall_calls == ["研究查询"]
    assert conductor._memory_docs
    assert conductor._memory_docs[0].citation_id == 1
    assert any(
        document.origin == Origin.MEMORY for document in context.sources
    )


@pytest.mark.asyncio
async def test_recall_memory_skips_non_top_level():
    manager = FakeMemoryManager([memory_doc()])
    conductor = ResearchConductor(
        FakeResearcher(manager=manager, parent_query="parent")
    )

    await conductor._recall_memory()

    assert manager.recall_calls == []
    assert conductor._memory_docs == []


def test_prefix_memory_string_and_list():
    conductor = ResearchConductor(FakeResearcher())
    conductor._memory_docs = [memory_doc()]
    text = "来源：https://web.example/1\n标题：网页\n内容：网页内容\n"

    prefixed = conductor._prefix_memory(text)
    list_prefixed = conductor._prefix_memory(["a", "b"])

    # 2026-12-27：记忆块包进背景区（<background_context>），不占编号、不进 References
    assert prefixed.startswith("<background_context>")
    assert "<background_context>\n来源：https://memory.example/1" in prefixed
    assert "[记忆]" in prefixed
    assert text in prefixed
    assert isinstance(list_prefixed, list)
    assert list_prefixed[0].startswith("<background_context>")
    assert list_prefixed[1:] == ["a", "b"]


def test_prefix_memory_is_noop_without_memory():
    conductor = ResearchConductor(FakeResearcher())

    assert conductor._prefix_memory("x") == "x"
    assert conductor._prefix_memory(["a"]) == ["a"]


@pytest.mark.asyncio
async def test_write_episodic_memory_builds_snapshot_and_excludes_memory_sources():
    context = ResearchContext()
    context.observe([web_doc(), memory_doc()])
    context.record_sub_query("q1")
    context.record_sub_query("q2")
    manager = FakeMemoryManager()
    conductor = ResearchConductor(
        FakeResearcher(context=context, manager=manager)
    )
    conductor._run_id = "run-1"

    await conductor._write_episodic_memory("context text")

    snapshot = manager.write_calls[0]
    assert snapshot.run_id == "run-1"
    assert snapshot.query == "研究查询"
    assert snapshot.sub_queries == ["q1", "q2"]
    assert snapshot.source_urls == ["https://web.example/1"]
    assert snapshot.context_text == "context text"


@pytest.mark.asyncio
async def test_write_episodic_memory_skips_without_sources():
    manager = FakeMemoryManager()
    conductor = ResearchConductor(
        FakeResearcher(context=ResearchContext(), manager=manager)
    )

    await conductor._write_episodic_memory("context")

    assert manager.write_calls == []


@pytest.mark.asyncio
async def test_write_episodic_memory_skips_non_top_level():
    context = ResearchContext()
    context.observe([web_doc()])
    manager = FakeMemoryManager()
    conductor = ResearchConductor(
        FakeResearcher(
            context=context, manager=manager, parent_query="parent"
        )
    )

    await conductor._write_episodic_memory("context")

    assert manager.write_calls == []


def test_agent_disabled_does_not_create_db(monkeypatch, tmp_path):
    from gpt_researcher import GPTResearcher

    monkeypatch.setenv("MEMORY_ENABLED", "false")
    db_path = Path(tmp_path / "memory.sqlite3")

    researcher = GPTResearcher(
        query="q", agent="研究员", role="角色", verbose=False, websocket=None
    )

    assert researcher.episodic_memory is None
    assert not db_path.exists()


def test_agent_enabled_creates_manager_without_sqlite(monkeypatch, tmp_path):
    """D4：存储迁移到 Qdrant——启用记忆时创建管理器，不再创建 SQLite 文件。"""
    from gpt_researcher import GPTResearcher

    monkeypatch.setenv("MEMORY_ENABLED", "true")
    db_path = Path(tmp_path / "memory.sqlite3")

    researcher = GPTResearcher(
        query="q", agent="研究员", role="角色", verbose=False, websocket=None
    )

    assert researcher.episodic_memory is not None
    assert researcher.episodic_memory.scope == "test-scope"
    assert not db_path.exists()


def test_agent_survives_unreachable_memory_dependencies(monkeypatch):
    """记忆依赖不可达不影响后端初始化（懒接线，故障在首次使用时降级）。"""
    from gpt_researcher import GPTResearcher

    monkeypatch.setenv("MEMORY_ENABLED", "true")
    monkeypatch.setenv("MEMORY_QDRANT_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("MEMORY_RERANK_URL", "http://127.0.0.1:1")

    researcher = GPTResearcher(
        query="q", agent="研究员", role="角色", verbose=False, websocket=None
    )

    assert researcher.episodic_memory is not None


@pytest.mark.asyncio
async def test_recall_memory_swallows_manager_exception_and_traces():
    handler = FakeJsonHandler()
    conductor = ResearchConductor(
        FakeResearcher(context=ResearchContext(), manager=ExplodingManager())
    )
    conductor.json_handler = handler

    await conductor._recall_memory()

    assert conductor._memory_docs == []
    errors = [
        payload
        for event, payload in handler.events
        if event == "memory.error"
    ]
    assert errors[0]["stage"] == "recall.manager"


@pytest.mark.asyncio
async def test_write_episodic_memory_swallows_manager_exception_and_traces():
    context = ResearchContext()
    context.observe([web_doc()])
    handler = FakeJsonHandler()
    conductor = ResearchConductor(
        FakeResearcher(context=context, manager=ExplodingManager())
    )
    conductor.json_handler = handler
    conductor._run_id = "run-1"

    await conductor._write_episodic_memory("context")

    errors = [
        payload
        for event, payload in handler.events
        if event == "memory.error"
    ]
    assert errors[0]["stage"] == "write.manager"
    assert errors[0]["run_id"] == "run-1"


def test_agent_invalid_db_path_ignored_by_qdrant_wiring(monkeypatch, tmp_path):
    """SQLite 路径配置不再影响 Qdrant 接线：非法路径不再禁用记忆。"""
    from gpt_researcher import GPTResearcher

    handler = FakeJsonHandler()
    monkeypatch.setenv("MEMORY_ENABLED", "true")
    monkeypatch.setenv("MEMORY_DB_PATH", str(tmp_path))
    monkeypatch.setattr(
        "gpt_researcher.agent.get_task_json_handler", lambda: handler
    )

    researcher = GPTResearcher(
        query="q", agent="研究员", role="角色", verbose=False, websocket=None
    )

    assert researcher.episodic_memory is not None
    assert not any(
        event == "memory.error" and payload.get("stage") == "init"
        for event, payload in handler.events
    )


def test_prefix_memory_injects_gap_note_without_docs():
    conductor = ResearchConductor(FakeResearcher())
    conductor._memory_gaps = ["最低资本是多少", "储备比例要求多少"]

    prefixed = conductor._prefix_memory("x")
    assert "资料缺口" in prefixed
    assert "最低资本是多少" in prefixed
    assert "<background_context>" in prefixed
    assert prefixed.endswith("x")


def test_prefix_memory_injects_gap_note_with_docs():
    conductor = ResearchConductor(FakeResearcher())
    conductor._memory_docs = [memory_doc()]
    conductor._memory_gaps = ["储备比例要求多少"]

    prefixed = conductor._prefix_memory("context")
    assert prefixed.startswith("<background_context>\n来源：https://memory.example/1")
    assert "资料缺口" in prefixed
    assert "context" in prefixed


def test_prefix_memory_skips_memory_block_when_url_already_in_context():
    """同开检查回归：记忆摘要指向的地址已在本轮上下文里时，不再重复注入同地址记忆块。"""
    conductor = ResearchConductor(FakeResearcher())
    conductor._memory_docs = [memory_doc("https://web.example/1")]
    text = "来源：https://web.example/1\n标题：网页\n内容：网页内容\n"

    prefixed = conductor._prefix_memory(text)

    assert "[记忆]" not in prefixed
    assert prefixed == text


def test_prefix_memory_keeps_memory_block_when_url_is_new():
    conductor = ResearchConductor(FakeResearcher())
    conductor._memory_docs = [memory_doc("https://memory.example/1")]
    text = "来源：https://web.example/1\n标题：网页\n内容：网页内容\n"

    prefixed = conductor._prefix_memory(text)

    assert "[记忆]" in prefixed
    assert prefixed.startswith("<background_context>\n来源：https://memory.example/1")
