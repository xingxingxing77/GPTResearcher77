"""plan/61 P0：工作记忆状态机与证据台账单测。"""

from __future__ import annotations

from gpt_researcher.context.context_model import Origin, SourceDocument
from gpt_researcher.context.research_context import ResearchContext


def make_doc(url: str, content: str) -> SourceDocument:
    return SourceDocument(url=url, title="", content=content, origin=Origin.WEB)


def test_status_flow_running_done_and_gap() -> None:
    rc = ResearchContext(core_query="q")
    entry = rc.begin_sub_query("子查询 A")
    assert entry is not None
    assert entry.status == "running"
    assert entry.attempts == 1

    rc.finish_sub_query("子查询 A", "done")
    assert entry.status == "done"
    assert entry.zero_reason == "unknown"
    assert rc.gap_query_ids() == [entry.query_id]


def test_failed_records_reason_and_attempts() -> None:
    rc = ResearchContext(core_query="q")
    entry = rc.begin_sub_query("子查询 B")
    rc.finish_sub_query("子查询 B", "failed", fail_reason="boom")
    assert entry.status == "failed"
    assert entry.fail_reason == "boom"
    assert entry.zero_reason == "processing_error"
    assert rc.gap_query_ids() == [entry.query_id]

    rc.begin_sub_query("子查询 B")
    assert entry.attempts == 2
    assert entry.status == "running"


def test_link_evidence_dedup_and_ledger() -> None:
    rc = ResearchContext(core_query="q")
    docs = rc.observe(
        [make_doc("https://a.example/1", "证据一"), make_doc("https://a.example/2", "证据二")]
    )
    entry = rc.begin_sub_query("子查询 C")
    rc.link_evidence(entry.query_id, docs)
    rc.link_evidence(entry.query_id, docs)  # 重复挂载不重复计数

    assert entry.evidence_refs == [d.citation_id for d in docs]
    assert len(rc.state.evidence) == 2
    assert all(ref.query_ids == [entry.query_id] for ref in rc.state.evidence)
    assert entry.zero_reason == ""
    assert rc.gap_query_ids() == []


def test_evidence_linked_to_explicit_query_only() -> None:
    rc = ResearchContext(core_query="q")
    docs = rc.observe([make_doc("https://b.example/1", "证据"), make_doc("https://b.example/2", "证据二")])
    first = rc.begin_sub_query("子查询 D1")
    second = rc.begin_sub_query("子查询 D2")
    rc.link_evidence(first.query_id, [docs[0]])
    rc.link_evidence(second.query_id, [docs[1]])

    assert first.evidence_refs == [docs[0].citation_id]
    assert second.evidence_refs == [docs[1].citation_id]
    by_id = {ref.citation_id: ref for ref in rc.state.evidence}
    assert by_id[docs[0].citation_id].query_ids == [first.query_id]
    assert by_id[docs[1].citation_id].query_ids == [second.query_id]


def test_default_record_sub_query_stays_pending() -> None:
    """开关关闭时旧路径仍只登记 pending，不产生证据台账。"""
    rc = ResearchContext(core_query="q")
    entry = rc.record_sub_query("子查询 E")
    assert entry.status == "pending"
    assert entry.attempts == 0
    assert rc.state.evidence == []
    assert rc.gap_query_ids() == []
