"""M1 单测：数据模型归一化（C1）+ 账本契约（C2/C3/C5/C6）。"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gpt_researcher.context.context_model import Origin, SourceDocument
from gpt_researcher.context.research_context import ResearchContext


# ---------------------------------------------------------------- C1 / 归一化

def test_source_document_content_never_none():
    doc = SourceDocument(url="", title="", content=None, origin=Origin.WEB)  # type: ignore[arg-type]
    assert doc.content == ""


def test_observe_normalizes_dict_key_variants():
    ctx = ResearchContext()
    added = ctx.observe(
        [
            {"href": "https://a.example/", "body": "正文A", "title": "标题A"},
            {"url": "https://b.example/", "raw_content": "正文B"},
            {"source": "https://c.example/", "content": "正文C", "Title": "标题C"},
            {"content": "MCP 内容", "source_type": "mcp"},
        ]
    )
    assert len(added) == 4
    assert [d.url for d in added] == [
        "https://a.example/", "https://b.example/", "https://c.example/", "",
    ]
    assert [d.content for d in added] == ["正文A", "正文B", "正文C", "MCP 内容"]
    assert added[3].origin is Origin.MCP
    assert added[0].origin is Origin.WEB


def test_observe_copies_source_document_and_assigns_citation():
    ctx = ResearchContext()
    original = SourceDocument(url="u", title="t", content="c", origin=Origin.LOCAL)
    (added,) = ctx.observe([original])
    assert added.citation_id == 1
    # 入账副本持有 citation，原对象不受污染
    assert original.citation_id is None
    assert added is not original


def test_observe_normalizes_none_fields_to_empty_strings():
    ctx = ResearchContext()
    (added,) = ctx.observe([{"url": None, "title": None, "raw_content": None}])
    assert (added.url, added.title, added.content) == ("", "", "")


# ---------------------------------------------------------------- C2 / C3

def test_observe_idempotent_and_order_stable():
    ctx = ResearchContext()
    batch = [
        {"url": "u1", "raw_content": "c1"},
        {"url": "u2", "raw_content": "c2"},
        {"url": "u1", "raw_content": "c1"},  # 完全重复
    ]
    first = ctx.observe(batch)
    assert [d.url for d in first] == ["u1", "u2"]
    again = ctx.observe(batch)
    assert again == []
    # 首次出现序在重复观察后不变
    assert [d.url for d in ctx.sources] == ["u1", "u2"]
    # 同 url 不同内容 = 不同条目（键含内容指纹）
    (third,) = ctx.observe([{"url": "u1", "raw_content": "c1-v2"}])
    assert [d.url for d in ctx.sources] == ["u1", "u2", "u1"]


def test_citation_ids_monotonic_and_stable():
    ctx = ResearchContext()
    docs = ctx.observe([{"url": f"u{i}", "raw_content": f"c{i}"} for i in range(5)])
    assert [d.citation_id for d in docs] == [1, 2, 3, 4, 5]
    assert [d.citation_id for d in ctx.sources] == [1, 2, 3, 4, 5]  # 会话内稳定
    (new,) = ctx.observe([{"url": "u-new", "raw_content": "c-new"}])
    assert new.citation_id == 6  # 单调递增


# ---------------------------------------------------------------- C6

def test_observe_never_raises_on_bad_input():
    ctx = ResearchContext()
    added = ctx.observe([None, 12345, {"url": "ok", "raw_content": "fine"}])  # type: ignore[list-item]
    assert len(added) == 1
    assert added[0].url == "ok"


def test_observe_swallows_normalize_crash():
    """dict 子类在属性访问时抛异常 → 账本 warn+skip，不向上抛（C6）。"""

    class Boom(dict):
        def get(self, *args, **kwargs):
            raise RuntimeError("boom")

    ctx = ResearchContext()
    added = ctx.observe([Boom(), {"url": "ok", "raw_content": "fine"}])
    assert len(added) == 1


# ---------------------------------------------------------------- C5 / TaskState

def test_note_learning_idempotent_append_only():
    ctx = ResearchContext()
    assert ctx.note_learning("要点一", "https://src/") is True
    assert ctx.note_learning("要点一", "https://src/") is False  # 幂等
    assert ctx.note_learning("要点一", "https://other/") is True  # 不同引用 = 不同条目
    assert ctx.note_learning("   ", None) is False  # 空文本拒绝
    assert [l.text for l in ctx.state.learnings] == ["要点一", "要点一"]


def test_record_visit_ordered_dedup():
    ctx = ResearchContext()
    assert ctx.record_visit(["u1", "u2", "u1", "", "u3"]) == ["u1", "u2", "u3"]
    assert ctx.record_visit(["u2"]) == []
    assert ctx.visited_urls == ["u1", "u2", "u3"]


def test_record_sub_query_upsert_and_open_questions():
    ctx = ResearchContext()
    entry = ctx.record_sub_query("子查询A")
    assert entry is not None and entry.status == "pending" and entry.query_id == 1
    same = ctx.record_sub_query("子查询A", status="done")
    assert same is entry and entry.status == "done"
    assert len(ctx.state.sub_queries) == 1  # 幂等：不重复追加
    assert ctx.record_sub_query("  ") is None
    assert ctx.add_open_question("追问1") is True
    assert ctx.add_open_question("追问1") is False
    assert ctx.state.open_questions == ["追问1"]


# ---------------------------------------------------------------- 行为等价桥

def test_set_result_str_list_none_semantics():
    ctx = ResearchContext()
    ctx.set_result("文本结果")
    assert ctx.context_value == "文本结果"
    assert ctx.text_view() == "文本结果"
    ctx.set_result(["a", "b"])
    assert ctx.context_value == ["a", "b"]
    assert ctx.text_view() == "a\n\nb"
    ctx.set_result(None)
    assert ctx.context_value == []
    assert ctx.text_view() == ""


def test_set_result_list_of_dicts_feeds_structured_ledger():
    ctx = ResearchContext()
    ctx.set_result([{"url": "u1", "raw_content": "c1"}, "纯文本项"])
    assert [d.url for d in ctx.sources] == ["u1"]
    assert ctx.context_value == [{"url": "u1", "raw_content": "c1"}, "纯文本项"]
