"""计划 117 任务 3：补查、补写、交付规则与写报告接线。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from gpt_researcher.context.context_model import EvidenceRef, FacetStatus, SubQueryStatus
from gpt_researcher.context.research_context import ResearchContext
from gpt_researcher.events import EventBus
from gpt_researcher.stages import answer_gap_closure as closure_mod
from gpt_researcher.stages import report_writer as writer_mod
from gpt_researcher.stages.answer_gap_closure import close_answer_gaps


class _FakeWS:
    def __init__(self):
        self.sent = []

    async def send_json(self, payload):
        self.sent.append(payload)


class _FakeConductor:
    def __init__(self, result=None, delay=0.0, ctx=None):
        self.calls = []
        self.result = result or {}
        self.delay = delay
        self.ctx = ctx

    async def research_facet_texts(self, texts, query_domains):
        self.calls.append(list(texts))
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.ctx is not None:
            for index, text in enumerate(texts, 1):
                entry = self.ctx.record_sub_query(text)
                entry.evidence_refs = [index]
                self.ctx.state.evidence.append(
                    EvidenceRef(
                        citation_id=index,
                        url=f"https://gap.example/{index}",
                        content_hash=f"h{index}",
                        first_query_id=entry.query_id,
                        query_ids=[entry.query_id],
                    )
                )
        return {text: self.result.get(text, "") for text in texts}


class _FakeResearcher:
    def __init__(self, ctx, *, report_type="research_report", enabled=True, conductor=None, websocket=None):
        self.research_context = ctx
        self.cfg = SimpleNamespace(
            answer_gap_closure=enabled,
            working_memory_ledger=False,
            working_memory_plan_coverage=False,
            working_memory_answer_coverage=False,
            working_memory_declaration_gate=False,
            working_memory_retry=False,
            working_memory_query_variants=False,
            working_memory_ledger_semantic=False,
            working_memory_weak_evidence=False,
            working_memory_llm_rewrite=False,
            agent_role=None,
        )
        self.report_type = report_type
        self.parent_query = ""
        self.query = "测试任务"
        self.research_conductor = conductor
        self.websocket = websocket
        self.events = EventBus()
        self.query_domains = []
        self.kwargs = {}
        self.role = "研究员"
        self.report_source = "web"
        self.tone = "Objective"
        self.headers = {}

    @property
    def context(self):
        return self.research_context.context_value


def _reporter(ctx, **kwargs):
    return SimpleNamespace(researcher=_FakeResearcher(ctx, **kwargs))


def _make_ctx(facets, sub_queries=None, *, query="测试任务"):
    ctx = ResearchContext()
    ctx.state.core_query = query
    ctx.state.facets = list(facets)
    ctx.state.sub_queries = list(sub_queries or [])
    ctx.record_answer_coverage_meta(source="llm", measured=True, seconds=0.1, error="")
    return ctx


def _facet(fid, *, answer="missing", evidence="missing", covered_by=None, text=None):
    return FacetStatus(
        facet_id=fid,
        text=text or f"方面{fid}是什么？",
        answer_status=answer,
        evidence_status=evidence,
        covered_by=list(covered_by or []),
    )


def _sub(qid, zero_reason="", text=None):
    return SubQueryStatus(
        query_id=qid,
        text=text or f"查询{qid}",
        status="done",
        zero_reason=zero_reason,
    )


def _first_state(*, evidence_covered=True):
    ctx = _make_ctx(
        [
            _facet(1, answer="answered", evidence="covered"),
            _facet(
                2,
                answer="missing",
                evidence="covered" if evidence_covered else "missing",
                covered_by=[] if evidence_covered else [1],
            ),
        ],
        [] if evidence_covered else [_sub(1, "retrieval_error")],
    )
    ctx.set_result("第一稿上下文")
    return ctx


def _set_second_answers(ctx, statuses):
    for facet, status in zip(ctx.state.facets, statuses):
        facet.answer_status = status
        facet.answer_quote = "第二稿摘句" if status == "answered" else ""
        facet.answer_quote_raw = facet.answer_quote
        facet.answer_verified_by = "l1" if status == "answered" else ""
        facet.facts_source = "none"
        facet.slots = []
        facet.uncovered_segments = []
        facet.report_absences = []


@pytest.mark.asyncio
async def test_rewrite_only_delivers_second_when_more_answered():
    ctx = _first_state()
    calls = {"regen": [], "recheck": []}

    async def regenerate(instruction):
        calls["regen"].append(instruction)
        return "第二稿报告"

    async def recheck(report):
        calls["recheck"].append(report)
        _set_second_answers(ctx, ["answered", "answered"])
        ctx.record_answer_coverage_meta(source="llm", measured=True, seconds=0.1, error="")

    outcome = await close_answer_gaps(
        _reporter(ctx), "第一稿报告", regenerate=regenerate, recheck=recheck, query_domains=[]
    )
    assert len(calls["regen"]) == 1
    assert "方面2是什么？" in calls["regen"][0]
    assert outcome.delivered == "second" and outcome.report == "第二稿报告"
    assert outcome.answered_before == 1 and outcome.answered_after == 2
    assert ctx.state.facets[1].answer_status == "answered"
    assert ctx.state.closure_meta["delivered"] == "second"
    assert "answer_gap_closure" in ctx.export_task_memory()


@pytest.mark.asyncio
async def test_second_not_better_restores_first_answers_and_delivers_first():
    ctx = _first_state()

    async def regenerate(instruction):
        return "第二稿报告"

    async def recheck(report):
        _set_second_answers(ctx, ["missing", "answered"])
        ctx.record_answer_coverage_meta(source="llm", measured=True, seconds=0.1, error="")

    outcome = await close_answer_gaps(
        _reporter(ctx), "第一稿报告", regenerate=regenerate, recheck=recheck, query_domains=[]
    )
    assert outcome.delivered == "first" and outcome.report == "第一稿报告"
    assert ctx.state.facets[0].answer_status == "answered"
    assert ctx.state.facets[1].answer_status == "missing"
    assert ctx.state.facets[0].answer_quote == ""


@pytest.mark.asyncio
async def test_second_recheck_incomplete_restores_first_meta():
    ctx = _first_state()

    async def regenerate(instruction):
        return "第二稿报告"

    async def recheck(report):
        _set_second_answers(ctx, ["answered", "answered"])
        ctx.record_answer_coverage_meta(source="fallback", measured=False, seconds=0.1, error="x")

    outcome = await close_answer_gaps(
        _reporter(ctx), "第一稿报告", regenerate=regenerate, recheck=recheck, query_domains=[]
    )
    assert outcome.delivered == "first"
    assert ctx.state.answer_coverage_source == "llm"
    assert ctx.state.answer_coverage_measured is True
    assert ctx.state.facets[1].answer_status == "missing"


@pytest.mark.asyncio
async def test_empty_second_report_delivers_first():
    ctx = _first_state()

    async def regenerate(instruction):
        return ""

    async def recheck(report):
        raise AssertionError("空第二稿不应再核对")

    outcome = await close_answer_gaps(
        _reporter(ctx), "第一稿报告", regenerate=regenerate, recheck=recheck, query_domains=[]
    )
    assert outcome.delivered == "first" and outcome.report == "第一稿报告"


@pytest.mark.asyncio
async def test_regenerate_exception_delivers_first_without_raise():
    ctx = _first_state()

    async def regenerate(instruction):
        raise RuntimeError("生成失败")

    async def recheck(report):
        raise AssertionError("异常时不应核对")

    outcome = await close_answer_gaps(
        _reporter(ctx), "第一稿报告", regenerate=regenerate, recheck=recheck, query_domains=[]
    )
    assert outcome.delivered == "first"
    assert outcome.error == "RuntimeError"


@pytest.mark.asyncio
async def test_research_then_rewrite_uses_facet_texts_and_appends_fragment():
    ctx = _make_ctx(
        [_facet(1, answer="missing", evidence="missing", covered_by=[1], text="缺失方面原文？")],
        [_sub(1, "retrieval_error")],
    )
    ctx.set_result("原上下文")
    conductor = _FakeConductor({"缺失方面原文？": "补查得的片段"}, ctx=ctx)

    async def regenerate(instruction):
        assert "缺失方面原文？" in instruction
        return "第二稿报告"

    async def recheck(report):
        _set_second_answers(ctx, ["answered"])
        ctx.record_answer_coverage_meta(source="llm", measured=True, seconds=0.1, error="")

    outcome = await close_answer_gaps(
        _reporter(ctx, conductor=conductor),
        "第一稿报告",
        regenerate=regenerate,
        recheck=recheck,
        query_domains=[],
    )
    assert conductor.calls == [["缺失方面原文？"]]
    assert outcome.searched == ["缺失方面原文？"]
    assert "补查得的片段" in ctx.context_value
    assert outcome.delivered == "second"


@pytest.mark.asyncio
async def test_research_timeout_is_recorded_and_delivers_first(monkeypatch):
    ctx = _make_ctx(
        [_facet(1, answer="missing", evidence="missing", covered_by=[1], text="缺失方面原文？")],
        [_sub(1, "retrieval_error")],
    )
    monkeypatch.setattr(closure_mod, "_CLOSURE_RESEARCH_TIMEOUT_S", 0.05)
    conductor = _FakeConductor({"缺失方面原文？": "迟到片段"}, delay=0.2)

    async def regenerate(instruction):
        raise AssertionError("超时后没拿到证据，不应补写")

    async def recheck(report):
        raise AssertionError("不应核对")

    outcome = await close_answer_gaps(
        _reporter(ctx, conductor=conductor),
        "第一稿报告",
        regenerate=regenerate,
        recheck=recheck,
        query_domains=[],
    )
    assert outcome.delivered == "first"
    assert outcome.error == "TimeoutError"
    assert "迟到片段" not in ctx.context_value


@pytest.mark.asyncio
async def test_subtopic_report_does_not_trigger():
    ctx = _first_state()

    async def regenerate(instruction):
        raise AssertionError("子主题报告不应触发")

    async def recheck(report):
        raise AssertionError("子主题报告不应触发")

    outcome = await close_answer_gaps(
        _reporter(ctx, report_type="subtopic_report"),
        "第一稿报告",
        regenerate=regenerate,
        recheck=recheck,
        query_domains=[],
    )
    assert not outcome.decision.triggered
    assert ctx.state.closure_meta is None


@pytest.mark.asyncio
async def test_writer_sends_report_complete_and_regenerate_disables_websocket(monkeypatch):
    ctx = _first_state()
    ws = _FakeWS()
    researcher = _FakeResearcher(ctx, websocket=ws)
    researcher.get_research_images = lambda: []
    researcher.add_costs = lambda *a, **k: None
    calls = []

    async def fake_generate(**kwargs):
        calls.append(kwargs)
        return "第一稿报告" if len(calls) == 1 else "第二稿报告"

    check_calls = {"n": 0}

    async def fake_check(report):
        check_calls["n"] += 1
        if check_calls["n"] == 1:
            _set_second_answers(ctx, ["answered", "missing"])
        else:
            _set_second_answers(ctx, ["answered", "answered"])
        ctx.record_answer_coverage_meta(source="llm", measured=True, seconds=0.1, error="")

    monkeypatch.setattr(writer_mod, "generate_report", fake_generate)
    reporter = writer_mod.ReportGenerator(researcher)
    monkeypatch.setattr(reporter, "_check_answer_coverage", fake_check)
    result = await reporter.write_report()
    assert result == "第二稿报告"
    assert len(calls) == 2
    assert calls[1]["websocket"] is None
    assert "方面2是什么？" in calls[1]["extra_system_instruction"]
    assert ws.sent and ws.sent[-1] == {"type": "report_complete", "output": "第二稿报告"}


@pytest.mark.asyncio
async def test_writer_closure_preserves_external_context(monkeypatch):
    ctx = _first_state()
    researcher = _FakeResearcher(ctx)
    researcher.get_research_images = lambda: []
    researcher.add_costs = lambda *a, **k: None
    calls = []

    async def fake_generate(**kwargs):
        calls.append(kwargs)
        return "第一稿报告" if len(calls) == 1 else "第二稿报告"

    check_calls = {"n": 0}

    async def fake_check(report):
        check_calls["n"] += 1
        if check_calls["n"] == 1:
            _set_second_answers(ctx, ["answered", "missing"])
        else:
            _set_second_answers(ctx, ["answered", "answered"])
        ctx.record_answer_coverage_meta(source="llm", measured=True, seconds=0.1, error="")

    monkeypatch.setattr(writer_mod, "generate_report", fake_generate)
    reporter = writer_mod.ReportGenerator(researcher)
    monkeypatch.setattr(reporter, "_check_answer_coverage", fake_check)
    result = await reporter.write_report(ext_context="外部上下文")
    assert result == "第二稿报告"
    assert calls[0]["context"] == "外部上下文"
    assert calls[1]["context"] == "外部上下文"


@pytest.mark.asyncio
async def test_writer_skips_closure_for_subtopic_report(monkeypatch):
    ctx = _first_state()
    researcher = _FakeResearcher(ctx, report_type="subtopic_report")
    researcher.get_research_images = lambda: []
    researcher.add_costs = lambda *a, **k: None
    calls = []

    async def fake_generate(**kwargs):
        calls.append(kwargs)
        return "子主题报告"

    async def fake_check(report):
        raise AssertionError("subtopic_report 不应触发闭环")

    monkeypatch.setattr(writer_mod, "generate_report", fake_generate)
    reporter = writer_mod.ReportGenerator(researcher)
    monkeypatch.setattr(reporter, "_check_answer_coverage", fake_check)
    result = await reporter.write_report()
    assert result.startswith("子主题报告")
    assert len(calls) == 1
