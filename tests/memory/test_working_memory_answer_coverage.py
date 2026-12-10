"""plan/69：答案覆盖检查 + 逐方面声明的异形夹具单测。

四组异形查询（无年份 / 无指标 / 开放式 / 多实体对比）走同一条核对路径，
证明机制只看"方面原文 × 报告正文"，不认年份、指标、实体、题型（AGENTS §0.5.7）。
每种情形都断言：报告正文逐字节不变、声明行只含方面原文和固定措辞、
账本里"判未答却没进声明"的方面数为 0。
"""

from __future__ import annotations

import asyncio
import json

import pytest

import gpt_researcher.context.research_context as research_context_mod
from gpt_researcher.config.variables.default import DEFAULT_CONFIG
from gpt_researcher.context.model import FacetStatus
from gpt_researcher.context.research_context import ResearchContext
from gpt_researcher.stages import writer as writer_mod
from gpt_researcher.stages.writer import ReportGenerator

HEADING = "## 未覆盖/未完成方面"
SUMMARY_LINE = "- 答案覆盖检查未完成（超时或解析失败），报告是否回答了其余方面未经逐项核对"
COUNT_LINE = "- 有 {n} 个方面未能覆盖或未能确认是否已回答（为避免列出您没有问到的内容，此处不逐条列出）"


@pytest.fixture
def list_facets(monkeypatch):
    """逐条列出形态（plan/70 机制全开前的打印形态）：断言逐行内容的测试用它。"""
    monkeypatch.setattr(research_context_mod, "_DECLARATION_LIST_FACETS", True)

# 每组：查询、3 个方面、报告正文（答了前两个方面）、正文中能当摘句的 3 句话
SHAPES = {
    "无年份": {
        "query": "这家营养补充剂厂商的核心原料来源是什么？质检流程如何？",
        "facets": ["核心原料来自哪些地区", "原料供应商共有几家", "质检流程包括哪些环节"],
        "body": (
            "## 原料情况\n\n核心原料主要来自东北平原和华北平原的种植基地。\n\n"
            "目前共有 3 家原料供应商，分别位于不同的省份。\n\n## 说明\n\n以上是原料部分的介绍。"
        ),
        "quotes": [
            "核心原料主要来自东北平原和华北平原的种植基地。",
            "目前共有 3 家原料供应商，分别位于不同的省份。",
            "以上是原料部分的介绍。",
        ],
        "gaps": ["东北平原", "原料供应商共有几家", "质检流程包括哪些环节"],
    },
    "无指标": {
        "query": "公司创始人的从业背景是什么？研发团队的规模有多大？",
        "facets": ["创始人在哪些公司工作过", "创始人的专业背景是什么", "研发团队分布在哪些城市"],
        "body": (
            "创始人曾在两家软件公司担任工程师，也做过产品设计。\n\n"
            "创始人的专业背景是机械工程。\n\n研发团队的情况另见附页。"
        ),
        "quotes": [
            "创始人曾在两家软件公司担任工程师，也做过产品设计。",
            "创始人的专业背景是机械工程。",
            "研发团队的情况另见附页。",
        ],
        "gaps": ["软件公司", "专业背景是什么", "研发团队分布在哪些城市"],
    },
    "开放式": {
        "query": "综合来看，这个开源项目的长期价值体现在哪些方面？",
        "facets": ["项目的长期价值体现在哪些方面", "项目的社区活跃度如何", "项目的主要风险有哪些"],
        "body": (
            "## 长期价值\n\n这个开源项目的长期价值体现在生态兼容、可扩展性和社区治理三个方面。\n\n"
            "社区每周都有新的贡献者加入，讨论区的问题响应及时。\n\n## 小结\n\n综合来看项目前景积极。"
        ),
        "quotes": [
            "这个开源项目的长期价值体现在生态兼容、可扩展性和社区治理三个方面。",
            "社区每周都有新的贡献者加入，讨论区的问题响应及时。",
            "综合来看项目前景积极。",
        ],
        "gaps": ["生态兼容", "社区活跃度如何", "项目的主要风险有哪些"],
    },
    "多实体对比": {
        "query": "方案 A 和方案 B 在部署成本、维护难度上有什么差异？",
        "facets": ["方案 A 和方案 B 的部署成本差异", "方案 A 和方案 B 的维护难度差异", "两个方案各自适合什么团队"],
        "body": (
            "### 部署成本\n\n方案 A 的部署成本较低，方案 B 需要额外的硬件投入。\n\n"
            "维护难度上，方案 A 只需一名兼职管理员，方案 B 需要专职团队。\n\n以上对比仅供参照。"
        ),
        "quotes": [
            "方案 A 的部署成本较低，方案 B 需要额外的硬件投入。",
            "维护难度上，方案 A 只需一名兼职管理员，方案 B 需要专职团队。",
            "以上对比仅供参照。",
        ],
        "gaps": ["部署成本", "维护难度差异", "两个方案各自适合什么团队"],
    },
}


class _FakeCfg:
    fast_llm_model = "fake-model"
    fast_llm_provider = "fake"
    llm_kwargs = {}
    agent_role = ""
    working_memory_ledger = True
    working_memory_plan_coverage = True
    working_memory_answer_coverage = True


def _make_researcher(shape: dict, **flags) -> _FakeResearcher:
    researcher = _FakeResearcher()
    researcher.query = shape["query"]
    researcher.cfg = _FakeCfg()
    for key, value in flags.items():
        setattr(researcher.cfg, key, value)
    researcher.research_context = ResearchContext(core_query=shape["query"])
    researcher.research_context.set_facets(
        [FacetStatus(facet_id=i + 1, text=text, covered_by=[1], status="covered")
         for i, text in enumerate(shape["facets"])]
    )
    return researcher


class _FakeResearcher:
    role = "分析员"
    report_type = "research_report"
    report_source = "web"
    tone = "客观"
    websocket = None
    headers = {}
    verbose = False
    kwargs = {}
    context = ["资料一：正文。", "资料二：正文。"]

    def get_research_images(self) -> list:
        return []

    def add_costs(self, *args, **kwargs) -> None:
        return None


def _reply(answers: list[dict]) -> str:
    return json.dumps({"answers": answers}, ensure_ascii=False)


def _answered(
    index: int,
    quote: str,
    coverage: str = "full",
    basis: str = "direct",
    unmet_slots: list[str] | None = None,
) -> dict:
    return {
        "facet_index": index,
        "coverage": coverage,
        "unmet_slots": list(unmet_slots or []),
        "basis": basis,
        "quote": quote,
    }


def _partial(index: int, quote: str, unmet_slots: list[str], basis: str = "direct") -> dict:
    return _answered(index, quote, coverage="partial", basis=basis, unmet_slots=unmet_slots)


def _missing(index: int, basis: str = "absence") -> dict:
    return {
        "facet_index": index,
        "coverage": "none",
        "unmet_slots": [],
        "basis": basis,
        "quote": "",
    }


def _write(monkeypatch, researcher, body: str, llm_reply, timeout: bool = False) -> tuple[str, dict]:
    """走完整的 ReportGenerator.write_report；返回 (最终报告, 捕获到的模型调用参数)。"""
    captured: dict = {}

    async def _fake_generate(**kwargs):
        return body

    async def _fake_llm(**kwargs):
        captured["llm"] = kwargs
        if isinstance(llm_reply, Exception):
            raise llm_reply
        return llm_reply

    async def _timeout(coro, timeout=None):
        captured["timeout"] = timeout
        coro.close()
        raise asyncio.TimeoutError()

    monkeypatch.setattr(writer_mod, "generate_report", _fake_generate)
    monkeypatch.setattr(writer_mod, "create_chat_completion", _fake_llm)
    if timeout:
        monkeypatch.setattr(asyncio, "wait_for", _timeout)

    async def _run() -> str:
        return await ReportGenerator(researcher).write_report()

    return asyncio.run(_run()), captured


def _declaration_lines(report: str) -> list[str]:
    assert HEADING in report, "应有声明小节"
    return [ln for ln in report.split(HEADING, 1)[1].splitlines() if ln.strip()]


def _assert_body_untouched(report: str, body: str) -> None:
    """声明小节之前的内容必须逐字节等于报告正文（只允许去掉正文末尾空白、补两个换行）。"""
    head = report.split(HEADING, 1)[0]
    assert head == body.rstrip() + "\n\n"


def _assert_no_missing_left_undeclared(researcher) -> None:
    """未答、未能确认和已答但有缺口的方面都必须逐条出现。"""
    report = researcher._last_report
    lines = _declaration_lines(report)
    ctx = researcher.research_context
    for index, facet in enumerate(ctx.state.facets):
        slots = ctx._facet_unmet_slots.get(index, [])
        if facet.answer_status == "missing":
            expected = f"- {facet.text}：报告未回答"
        elif facet.answer_status == "unknown":
            expected = f"- {facet.text}：未能确认报告是否回答"
        elif facet.answer_status == "answered" and slots:
            expected = f"- {facet.text}：部分回答，缺 {'、'.join(slots)}"
        else:
            expected = ""
        matching = [line for line in lines if facet.text in line]
        if expected:
            assert expected in matching, facet.text
        else:
            assert matching == [], facet.text


def _run_shape(monkeypatch, shape: dict, llm_reply, timeout: bool = False, **flags):
    researcher = _make_researcher(shape, **flags)
    report, captured = _write(monkeypatch, researcher, shape["body"], llm_reply, timeout=timeout)
    researcher._last_report = report
    return researcher, report, captured


# ---------------------------------------------------------------- 四组异形 × 四种情形


def test_all_answered_has_no_declaration(monkeypatch) -> None:
    for name, shape in SHAPES.items():
        reply = _reply([_answered(i, q) for i, q in enumerate(shape["quotes"])])
        researcher, report, _ = _run_shape(monkeypatch, shape, reply)
        assert report == shape["body"], name          # 正文原样，无声明小节
        state = researcher.research_context.state
        assert [f.answer_status for f in state.facets] == ["answered"] * 3, name
        assert [f.answer_quote for f in state.facets] == shape["quotes"], name
        assert [f.answer_quote_raw for f in state.facets] == shape["quotes"], name
        assert [f.answer_verified_by for f in state.facets] == ["l1"] * 3, name
        assert state.answer_coverage_source == "llm" and state.answer_coverage_measured is True, name
        assert researcher.research_context.answer_coverage == 1.0, name


def test_partial_answer_and_missing_are_both_visible_in_order(
    monkeypatch, list_facets
) -> None:
    for name, shape in SHAPES.items():
        reply = _reply(
            [
                _answered(0, shape["quotes"][0]),
                _partial(1, shape["quotes"][1], [shape["gaps"][1]]),
                _missing(2),
            ]
        )
        researcher, report, _ = _run_shape(monkeypatch, shape, reply)
        _assert_body_untouched(report, shape["body"])
        lines = _declaration_lines(report)
        assert lines == [
            f"- {shape['facets'][1]}：部分回答，缺 {shape['gaps'][1]}",
            f"- {shape['facets'][2]}：报告未回答",
        ], name
        assert [f.answer_status for f in researcher.research_context.state.facets] == [
            "answered",
            "answered",
            "missing",
        ], name
        _assert_no_missing_left_undeclared(researcher)
        assert abs(researcher.research_context.answer_coverage - 2 / 3) < 1e-9, name


def test_missing_reported_in_facet_order(monkeypatch, list_facets) -> None:
    shape = SHAPES["多实体对比"]
    reply = _reply([_missing(0), _answered(1, shape["quotes"][1]), _missing(2)])
    researcher, report, _ = _run_shape(monkeypatch, shape, reply)
    assert _declaration_lines(report) == [
        f"- {shape['facets'][0]}：报告未回答",
        f"- {shape['facets'][2]}：报告未回答",
    ]
    _assert_body_untouched(report, shape["body"])
    _assert_no_missing_left_undeclared(researcher)


def test_count_only_mode_prints_number_and_ledger(monkeypatch) -> None:
    """回滚形态（常量 False）：只印一行数量，不出现任何方面文字，账本记未判定/没印。"""
    monkeypatch.setattr(research_context_mod, "_DECLARATION_LIST_FACETS", False)
    shape = SHAPES["多实体对比"]
    reply = _reply([_answered(0, shape["quotes"][0]), _missing(1), _missing(2)])
    researcher, report, _ = _run_shape(monkeypatch, shape, reply)
    _assert_body_untouched(report, shape["body"])
    lines = _declaration_lines(report)
    assert lines == [COUNT_LINE.format(n=2)]
    assert all(text not in report for text in shape["facets"]), "只印数量下不得出现方面文字"
    state = researcher.research_context.state
    assert (state.declaration_gate_source, state.declaration_gate_seconds,
            state.declaration_gate_error) == ("off", 0.0, "")
    for facet in state.facets:
        assert facet.declaration_in_query is None
        assert facet.declaration_text == ""


def test_timeout_only_summary_line_and_180s_constant(monkeypatch) -> None:
    for name, shape in SHAPES.items():
        researcher, report, captured = _run_shape(monkeypatch, shape, None, timeout=True)
        assert captured["timeout"] == writer_mod._ANSWER_COVERAGE_TIMEOUT_S == 180, name
        assert _declaration_lines(report) == [SUMMARY_LINE], name
        _assert_body_untouched(report, shape["body"])
        state = researcher.research_context.state
        assert state.answer_coverage_source == "fallback" and state.answer_coverage_measured is False, name
        assert state.answer_coverage_error == "TimeoutError", name
        assert [f.answer_status for f in state.facets] == ["unknown"] * 3, name
        assert researcher.research_context.answer_coverage is None, name   # 未核对不得报 0%


def test_parse_failure_and_count_mismatch_only_summary(monkeypatch) -> None:
    bad_replies = {
        "不是 JSON": "parse_failed",
        json.dumps({"result": []}): "parse_failed",
        _reply([_missing(0), _missing(1)]): "count_mismatch",           # 少一条
        _reply([_missing(0), _missing(1), _missing(2), _missing(3)]): "count_mismatch",
        _reply([_missing(0), _missing(0), _missing(2)]): "index_mismatch",  # 编号重复
        _reply([_missing(0), _missing(1), _missing(5)]): "index_mismatch",  # 编号越界
        "": "empty_response",
    }
    for name, shape in SHAPES.items():
        for reply, error in bad_replies.items():
            researcher, report, _ = _run_shape(monkeypatch, shape, reply)
            _assert_body_untouched(report, shape["body"])
            assert _declaration_lines(report) == [SUMMARY_LINE], (name, error)
            state = researcher.research_context.state
            assert (state.answer_coverage_source, state.answer_coverage_error) == ("fallback", error), (name, error)
            assert [f.answer_status for f in state.facets] == ["unknown"] * 3, (name, error)
            assert researcher.research_context.answer_coverage is None, (name, error)


def test_quote_mismatch_only_that_facet_unknown(monkeypatch, list_facets) -> None:
    """原句对不上：只把该方面记 unknown 并写"未能确认"，其余方面照常，不作废整次核对。"""
    for name, shape in SHAPES.items():
        reply = _reply([_answered(0, shape["quotes"][0]), _answered(1, "这句不在报告里"), _missing(2)])
        researcher, report, _ = _run_shape(monkeypatch, shape, reply)
        _assert_body_untouched(report, shape["body"])
        # 两类行都按方面清单的顺序排列（"未能确认"的在前，因为它排在清单靠前）
        assert _declaration_lines(report) == [
            f"- {shape['facets'][1]}：未能确认报告是否回答",
            f"- {shape['facets'][2]}：报告未回答",
        ], name
        state = researcher.research_context.state
        assert state.answer_coverage_source == "llm" and state.answer_coverage_measured is True, name
        facets = state.facets
        assert [f.answer_status for f in facets] == ["answered", "unknown", "missing"], name
        assert facets[0].answer_quote == shape["quotes"][0] and facets[1].answer_quote == "", name
        # plan/70 修法二：判了已答但原句对不上，模型原样摘句仍留存，确认层级为空
        assert facets[1].answer_quote_raw == "这句不在报告里", name
        assert facets[1].answer_verified_by == "", name
        assert facets[0].answer_verified_by == "l1", name
        _assert_no_missing_left_undeclared(researcher)


def test_empty_quote_on_answered_is_unknown(monkeypatch, list_facets) -> None:
    for name, shape in SHAPES.items():
        reply = _reply([_answered(0, ""), _answered(1, shape["quotes"][1]), _missing(2)])
        researcher, report, _ = _run_shape(monkeypatch, shape, reply)
        assert researcher.research_context.state.facets[0].answer_status == "unknown", name
        assert f"- {shape['facets'][0]}：未能确认报告是否回答" in _declaration_lines(report), name


def test_llm_exception_is_fallback_not_delivery_failure(monkeypatch) -> None:
    for name, shape in SHAPES.items():
        researcher, report, _ = _run_shape(monkeypatch, shape, RuntimeError("连接断了"))
        assert report.startswith(shape["body"].rstrip()), name     # 报告照常交付
        assert _declaration_lines(report) == [SUMMARY_LINE], name
        assert researcher.research_context.state.answer_coverage_error == "RuntimeError", name


# ---------------------------------------------------------------- 输入与常量


def test_prompt_input_is_query_facets_and_body(monkeypatch) -> None:
    for name, shape in SHAPES.items():
        reply = _reply([_missing(i) for i in range(3)])
        _, _, captured = _run_shape(monkeypatch, shape, reply)
        prompt = captured["llm"]["messages"][0]["content"]
        assert prompt.startswith(writer_mod._ANSWER_COVERAGE_PROMPT), name
        tail = prompt.split(writer_mod._ANSWER_COVERAGE_PROMPT, 1)[1]
        assert f"原始任务：{shape['query']}" in tail, name
        assert "方面清单（编号从 0 开始）：" in tail, name
        for i, text in enumerate(shape["facets"]):
            assert f"{i}. {text}" in tail, name
        assert tail.rstrip().endswith(shape["body"].rstrip()), name   # 正文在最后
        assert HEADING not in tail, name                              # 送进去的正文不含声明小节
        kwargs = captured["llm"]
        assert kwargs["max_tokens"] == writer_mod._ANSWER_COVERAGE_MAX_TOKENS == 65536, name
        assert kwargs["temperature"] == 0.2, name
        assert kwargs["model"] == "fake-model" and kwargs["llm_provider"] == "fake", name
        assert callable(kwargs["cost_callback"]), name                # 花费必须记账


def test_prompt_excludes_declaration_section_model_may_have_written(monkeypatch) -> None:
    """正文里若已带同名声明小节，送进核对和比对原句的正文都要把它去掉。"""
    shape = SHAPES["开放式"]
    body_with_decl = shape["body"] + f"\n\n{HEADING}\n\n- {shape['facets'][2]}：报告未回答\n"
    reply = _reply([_answered(0, shape["quotes"][0]), _missing(1), _missing(2)])
    researcher = _make_researcher(shape)
    report, captured = _write(monkeypatch, researcher, body_with_decl, reply)
    prompt = captured["llm"]["messages"][0]["content"]
    assert prompt.rstrip().endswith(shape["body"]) and HEADING not in prompt
    # 原句以去掉声明小节后的正文为准
    assert researcher.research_context.state.facets[0].answer_status == "answered"


def test_config_default_on_after_v5_acceptance() -> None:
    """plan/75 形状卷 v5 两遍验收全过（悄悄漏答 0），答案覆盖检查落默认开。"""
    assert DEFAULT_CONFIG["WORKING_MEMORY_ANSWER_COVERAGE"] is True


# ---------------------------------------------------------------- 不核对的情况


def test_skipped_when_report_empty_or_fixed_refusal(monkeypatch) -> None:
    refusal = writer_mod._no_source_refusal(SHAPES["无指标"]["query"])
    for body in ("", "   \n", refusal):
        researcher = _make_researcher(SHAPES["无指标"])
        report, captured = _write(monkeypatch, researcher, body, "不该被调用")
        assert "llm" not in captured, "拒答或空报告不得调模型"
        state = researcher.research_context.state
        assert state.answer_coverage_source == "skipped" and state.answer_coverage_measured is False
        assert HEADING not in report


def test_off_when_switch_disabled_or_no_facets(monkeypatch) -> None:
    shape = SHAPES["无年份"]
    researcher, report, captured = _run_shape(
        monkeypatch, shape, shape["body"], "不该被调用", working_memory_answer_coverage=False
    )
    assert "llm" not in captured and HEADING not in report
    assert researcher.research_context.state.answer_coverage_source == "off"

    bare = _make_researcher(shape)
    bare.research_context.set_facets([])
    report2, captured2 = _write(monkeypatch, bare, shape["body"], "不该被调用")
    assert "llm" not in captured2 and HEADING not in report2
    assert bare.research_context.state.answer_coverage_source == "off"

    also_off = _run_shape(
        monkeypatch, shape, shape["body"], "不该被调用", working_memory_plan_coverage=False
    )
    assert "llm" not in also_off[2], "计划覆盖关闭时没有方面可用，不核对"


# ---------------------------------------------------------------- 与计划层声明的关系


def test_plan_level_listed_facet_not_duplicated(monkeypatch, list_facets) -> None:
    """计划层已经列出的方面（计划没覆盖/没检索到证据），答案层不再重复列一行。"""
    shape = SHAPES["多实体对比"]
    researcher = _make_researcher(shape)
    facets = researcher.research_context.state.facets
    facets[2].status = "uncovered"
    facets[2].covered_by = []
    facets[0].evidence_status = "missing"
    reply = _reply([_missing(0), _answered(1, shape["quotes"][1]), _missing(2)])
    report, _ = _write(monkeypatch, researcher, shape["body"], reply)
    assert _declaration_lines(report) == [
        f"- {shape['facets'][0]}：已规划但未检索到证据",
        f"- {shape['facets'][2]}：计划未覆盖",
    ]
    _assert_body_untouched(report, shape["body"])


def test_plan_level_line_comes_before_answer_lines(monkeypatch, list_facets) -> None:
    shape = SHAPES["无年份"]
    researcher = _make_researcher(shape)
    facets = researcher.research_context.state.facets
    facets[2].status = "uncovered"
    facets[2].covered_by = []
    reply = _reply([_missing(0), _answered(1, shape["quotes"][1]), _missing(2)])
    report, _ = _write(monkeypatch, researcher, shape["body"], reply)
    assert _declaration_lines(report) == [
        f"- {shape['facets'][2]}：计划未覆盖",
        f"- {shape['facets'][0]}：报告未回答",
    ]


def test_unknown_facet_not_declared_when_check_incomplete(monkeypatch) -> None:
    """整次核对没完成时，方面全是 unknown，但不得冒出"未能确认"的逐方面行。"""
    shape = SHAPES["开放式"]
    _, report, _ = _run_shape(monkeypatch, shape, "不是 JSON")
    lines = _declaration_lines(report)
    assert lines == [SUMMARY_LINE]
    assert not any("未能确认" in ln for ln in lines)


def test_existing_lines_keep_their_place(monkeypatch, list_facets) -> None:
    """既有三类行（计划覆盖检查未完成、方面未展开、计划层方面行）位置不变，答案层接在后面。"""
    shape = SHAPES["无指标"]
    researcher = _make_researcher(shape)
    ctx = researcher.research_context
    facets = ctx.state.facets
    facets[0].status = "uncovered"
    facets[0].covered_by = []
    ctx._state.dropped_facets = 2
    ctx.record_plan_coverage_meta(
        source="fallback", measured=False, seconds=60.0, error="TimeoutError",
        backfill_reasons=[], dropped_facets=2, supplement_count=0,
    )
    reply = _reply([_missing(0), _missing(1), _missing(2)])
    report, _ = _write(monkeypatch, researcher, shape["body"], reply)
    assert _declaration_lines(report) == [
        "- 覆盖检查未完成（超时或解析失败），以下方面未经逐项核对",
        f"- {shape['facets'][0]}：计划未覆盖",
        f"- {shape['facets'][1]}：报告未回答",
        f"- {shape['facets'][2]}：报告未回答",
        "- 另有 2 个方面未展开",
    ]


# ---------------------------------------------------------------- 账本


def test_ledger_fields_and_ratio() -> None:
    ctx = ResearchContext(core_query="q")
    ctx.set_facets([FacetStatus(facet_id=i + 1, text=f"方面{i}") for i in range(4)])
    assert ctx.answer_coverage is None                       # 未核对 → None
    ctx.record_facet_answers([("answered", "原句"), ("missing", "多余的话"), ("unknown", "x"), ("bad", "y")])
    assert [f.answer_status for f in ctx.state.facets] == ["answered", "missing", "unknown", "unknown"]
    assert [f.answer_quote for f in ctx.state.facets] == ["原句", "", "", ""]
    assert ctx.answer_coverage is None                       # 还没记"核对完成"
    ctx.record_answer_coverage_meta(source="llm", measured=True, seconds=12.3, error="")
    assert ctx.answer_coverage == 0.25                       # 分母含 unknown
    assert (ctx.state.answer_coverage_source, ctx.state.answer_coverage_seconds) == ("llm", 12.3)


def test_record_facet_answers_ignores_extra_rows() -> None:
    ctx = ResearchContext(core_query="q")
    ctx.set_facets([FacetStatus(facet_id=1, text="只有一个")])
    assert ctx.record_facet_answers([("missing", ""), ("answered", "多出来的")]) == 1
    assert ctx.state.facets[0].answer_status == "missing"


# ---------------------------------------------------------------- 原句校验的写法统一


def test_normalize_quote_text_handles_width_punctuation_markdown_whitespace() -> None:
    norm = writer_mod._normalize_quote_text
    assert norm("２０２４年，营收为１２亿元。") == norm("2024 年, 营收为 12 亿元.")
    assert norm("“引号”里的内容") == norm('"引号"里的内容')
    assert norm("**加粗** 与 `代码` 与 [1] 引用") == "加粗与代码与引用"
    assert norm("方案**A**[12]的*成本*") == norm("方案 A 的成本")
    assert norm("| 项 | 值 |\n| 甲 | 乙 |") == "项值甲乙"      # 表格线是记号，单元格内容保留
    assert norm("[1-3]范围引用[2]") == "范围引用"
    assert norm("[注：这是内容]") == "[注:这是内容]"          # 非数字方括号是内容，不删
    assert norm("") == "" and norm(None) == ""


def test_quote_in_report_accepts_formatting_differences() -> None:
    body = (
        "## 结论\n\n**核心原料**主要来自东北平原和华北平原的种植基地 [1]。\n\n"
        "| 项目 | 数量 |\n|---|---|\n| 供应商 | 3 家 |\n\n"
        "２０２４年，营收为１２亿元。"
    )
    assert writer_mod._quote_in_report("核心原料主要来自东北平原和华北平原的种植基地。", body)
    assert writer_mod._quote_in_report("核心原料 主要来自 东北平原", body)
    assert writer_mod._quote_in_report("2024 年, 营收为 12 亿元.", body)
    assert writer_mod._quote_in_report("| 供应商 | 3 家 |", body)


def test_quote_in_report_rejects_foreign_or_empty_quote() -> None:
    body = "核心原料主要来自东北平原。"
    assert writer_mod._quote_in_report("", body) is False
    assert writer_mod._quote_in_report("   ", body) is False
    assert writer_mod._quote_in_report("核心原料来自华南地区。", body) is False


def test_quote_in_report_raw_mode_when_normalization_off(monkeypatch) -> None:
    """回滚方式：关掉写法统一后退回原文子串比对。"""
    monkeypatch.setattr(writer_mod, "_ANSWER_QUOTE_NORMALIZE", False)
    body = "**核心原料**主要来自东北平原。"
    assert writer_mod._quote_in_report("**核心原料**主要来自东北平原。", body) is True
    assert writer_mod._quote_in_report("核心原料主要来自东北平原。", body) is False   # 不再帮忙统一写法
    assert writer_mod._normalize_quote_text("Ａ Ｂ") == "Ａ Ｂ"


# ---------------------------------------------------------------- plan/78：引文满足信息位


_MISSING_FIELD = object()


def _coverage_run(
    facet: str,
    body: str,
    coverage: str,
    unmet_slots=_MISSING_FIELD,
    basis: str = "direct",
    quote: str = "",
):
    async def llm_call(prompt: str) -> str:
        assert prompt.startswith(writer_mod._ANSWER_COVERAGE_PROMPT)
        item = {
            "facet_index": 0,
            "coverage": coverage,
            "basis": basis,
            "quote": quote,
        }
        if unmet_slots is not _MISSING_FIELD:
            item["unmet_slots"] = unmet_slots
        return json.dumps({"answers": [item]}, ensure_ascii=False)

    return asyncio.run(
        writer_mod.check_answer_coverage_llm("问题", [facet], body, llm_call)
    )


def test_full_with_empty_slots_and_valid_quote_is_answered() -> None:
    body = "报告给出了收入数据，未提供利润数据。"
    statuses, meta = _coverage_run(
        "公司的收入和利润情况如何",
        body,
        "full",
        [],
        "direct",
        "报告给出了收入数据，未提供利润数据。",
    )
    assert statuses == ["answered"]
    assert meta["coverages"] == ["full"]
    assert meta["unmet_slots"] == [[]]


def test_partial_with_valid_slots_and_quote_is_answered() -> None:
    body = "报告给收入数据，但利润部分只说下一阶段计划改善。"
    statuses, meta = _coverage_run(
        "公司的收入和利润情况如何",
        body,
        "partial",
        ["  利润 情况如何  "],
        "direct",
        "报告给收入数据，但利润部分只说下一阶段计划改善。",
    )
    assert statuses == ["answered"]
    assert meta["unmet_slots"] == [["  利润 情况如何  "]]
    assert writer_mod._valid_unmet_slots(
        meta["unmet_slots"][0], "公司的收入和利润情况如何"
    ) == ["利润 情况如何"]


def test_none_is_missing() -> None:
    body = "下一阶段计划扩大覆盖范围。"
    statuses, meta = _coverage_run(
        "产品上市后的实际表现如何",
        body,
        "none",
        [],
        "direct",
        body,
    )
    assert statuses == ["missing"]
    assert meta["bases"] == ["direct"]


@pytest.mark.parametrize("slots", [[], None, "利润情况如何"])
def test_partial_without_valid_nonempty_slots_is_unknown(slots) -> None:
    body = "报告给出了收入数据。"
    statuses, meta = _coverage_run(
        "公司的收入和利润情况如何",
        body,
        "partial",
        slots,
        "direct",
        body,
    )
    assert statuses == ["unknown"]
    assert meta["unmet_slots"] == [[] if slots is None else slots]


def test_full_with_nonempty_slots_is_unknown() -> None:
    body = "报告给出了收入数据，也给出了利润数据。"
    statuses, meta = _coverage_run(
        "公司的收入和利润情况如何",
        body,
        "full",
        ["利润情况如何"],
        "direct",
        body,
    )
    assert statuses == ["unknown"]
    assert meta["unmet_slots"] == [["利润情况如何"]]


@pytest.mark.parametrize("slot", ["盈利表现", "收入利润"])
def test_partial_with_rewritten_or_foreign_slot_is_unknown(slot: str) -> None:
    body = "报告给出了收入数据。"
    statuses, meta = _coverage_run(
        "公司的收入和利润情况如何",
        body,
        "partial",
        [slot],
        "direct",
        body,
    )
    assert statuses == ["unknown"]
    assert meta["unmet_slots"] == [[slot]]


@pytest.mark.parametrize("slot", ["", " ", "利"])
def test_partial_with_empty_or_short_slot_is_unknown(slot: str) -> None:
    body = "报告给出了收入数据。"
    statuses, meta = _coverage_run(
        "公司的收入和利润情况如何",
        body,
        "partial",
        [slot],
        "direct",
        body,
    )
    assert statuses == ["unknown"]
    assert meta["unmet_slots"] == [[slot]]


@pytest.mark.parametrize("coverage", ["maybe", ""])
def test_invalid_coverage_is_unknown_not_fallback(coverage: str) -> None:
    body = "报告给出了收入数据。"
    statuses, meta = _coverage_run(
        "公司的收入情况如何",
        body,
        coverage,
        [],
        "direct",
        body,
    )
    assert statuses == ["unknown"]
    assert meta["source"] == "llm"
    assert meta["coverages"] == [coverage]


@pytest.mark.parametrize(
    "quote",
    ["", "报告提供了收入数据", "这句不在报告里"],
)
def test_invalid_quote_for_partial_is_unknown(quote: str) -> None:
    body = "报告给出了收入数据，未提供利润数据。"
    statuses, meta = _coverage_run(
        "公司的收入和利润情况如何",
        body,
        "partial",
        ["利润情况如何"],
        "direct",
        quote,
    )
    assert statuses == ["unknown"]
    assert meta["coverages"] == ["partial"]


def test_denial_quote_is_missing_not_answered() -> None:
    """单点明确缺失仍判 missing。"""
    body = "报告未提供质保条款的具体内容。其他内容。"
    statuses, meta = _coverage_run(
        "质保条款的具体内容是什么",
        body,
        "none",
        [],
        "absence",
        "报告未提供质保条款的具体内容。",
    )
    assert statuses == ["missing"] and meta["bases"] == ["absence"]


def test_existence_question_denial_is_answered() -> None:
    """存在性否认仍是具体回答。"""
    body = "报告未披露质保条款。"
    statuses, meta = _coverage_run(
        "报告有没有披露质保条款",
        body,
        "full",
        [],
        "existence",
        "报告未披露质保条款。",
    )
    assert statuses == ["answered"] and meta["bases"] == ["existence"]


def test_hedge_is_missing_not_answered() -> None:
    """纯推测仍判 missing。"""
    body = "客户评价可能较好，具体反馈尚待观察。"
    statuses, _meta = _coverage_run(
        "客户对服务的评价如何",
        body,
        "none",
        [],
        "hedge",
        "客户评价可能较好，具体反馈尚待观察。",
    )
    assert statuses == ["missing"]


@pytest.mark.parametrize("basis", ["absence", "hedge"])
def test_basis_does_not_override_explicit_quote_judgment(basis: str) -> None:
    body = "报告给出了收入数据。"
    statuses, meta = _coverage_run(
        "公司的收入情况如何",
        body,
        "full",
        [],
        basis,
        body,
    )
    assert statuses == ["answered"]
    assert meta["bases"] == [basis]


SHAPE_FACETS = [
    "公司海外渠道的打法是什么",              # 无年份
    "管理层的战略思路是什么",                # 无指标
    "市场对这款产品的反应如何",              # 开放式
    "甲公司与乙公司的交付能力差异是什么",    # 多实体对比
]


@pytest.mark.parametrize("facet", SHAPE_FACETS)
def test_absence_rule_is_shape_independent(facet: str) -> None:
    """U1：四种异形下，报告说没有该信息都判未答；存在性回答都判已答。"""
    body = "报告未提供相关信息。报告没有披露这件事。"
    denied, _ = _coverage_run(
        facet, body, "none", [], "absence", "报告未提供相关信息。"
    )
    existed, _ = _coverage_run(
        facet, body, "full", [], "existence", "报告没有披露这件事。"
    )
    assert denied == ["missing"]
    assert existed == ["answered"]


@pytest.mark.parametrize("facet", SHAPE_FACETS)
def test_partial_slot_comes_from_facet_original_for_each_shape(facet: str) -> None:
    body = "报告只给出了一条相关说明。"
    statuses, meta = _coverage_run(
        facet,
        body,
        "partial",
        [facet],
        "direct",
        body,
    )
    assert statuses == ["answered"]
    assert meta["unmet_slots"] == [[facet]]


@pytest.mark.parametrize(
    ("facet", "body", "quote", "slot"),
    [
        (
            "该设备何时完成安装并投入使用？",
            "项目于春季启动，设备安装已完成，并于随后投入使用。",
            "项目于春季启动，设备安装已完成",
            "何时完成安装并投入使用",
        ),
        (
            "项目整体建设周期是多长？",
            "准备阶段耗时两个月，主体施工阶段耗时五个月；整体周期未披露。",
            "准备阶段耗时两个月，主体施工阶段耗时五个月",
            "整体建设周期是多长",
        ),
        (
            "年度目标完成了多少？",
            "项目仍处于推进阶段，完成数据尚未公布。",
            "项目仍处于推进阶段，完成数据尚未公布。",
            "年度目标完成了多少",
        ),
        (
            "产品上市后的实际表现如何？",
            "产品已上市；下一阶段计划扩大覆盖范围。",
            "下一阶段计划扩大覆盖范围。",
            "产品上市后的实际表现如何",
        ),
    ],
)
def test_related_but_insufficient_quotes_keep_visible_slot(
    facet: str, body: str, quote: str, slot: str
) -> None:
    statuses, meta = _coverage_run(
        facet,
        body,
        "partial",
        [slot],
        "direct",
        quote,
    )
    assert statuses == ["answered"]
    assert meta["quotes"] == [quote]
    assert meta["unmet_slots"] == [[slot]]


# ---------------------------------------------------------------- 解析规则


def test_parse_accepts_out_of_order_indexes_and_code_fence() -> None:
    reply = "```json\n" + json.dumps(
        {"answers": [
            {"facet_index": 2, "coverage": "none", "unmet_slots": [],
             "basis": "absence", "quote": ""},
            {"facet_index": 0, "coverage": "full", "unmet_slots": [],
             "basis": "direct", "quote": "原句"},
            {"facet_index": 1, "coverage": "partial", "unmet_slots": ["缺口"],
             "basis": "direct", "quote": "另一句"},
        ]}, ensure_ascii=False
    ) + "\n```"
    rows, reason = writer_mod._parse_answer_coverage(reply, 3)
    assert reason == "" and rows == [
        ("full", [], "原句", "direct"),
        ("partial", ["缺口"], "另一句", "direct"),
        ("none", [], "", "absence"),
    ]


def test_parse_reads_fields_and_defaults_unknown_basis_to_direct() -> None:
    reply = json.dumps({"answers": [
        {"facet_index": 0, "coverage": "full", "unmet_slots": [],
         "basis": "absence", "quote": "q0"},
        {"facet_index": 1, "coverage": "partial", "unmet_slots": ["缺口"],
         "basis": "existence", "quote": "q1"},
        {"facet_index": 2, "coverage": "none",
         "basis": "hedge", "quote": "q2"},
        {"facet_index": 3, "coverage": "none",
         "basis": "不认识", "quote": ""},
        {"facet_index": 4, "coverage": "full", "unmet_slots": [],
         "quote": "q4"},
    ]}, ensure_ascii=False)
    rows, reason = writer_mod._parse_answer_coverage(reply, 5)
    assert reason == "" and rows == [
        ("full", [], "q0", "absence"),
        ("partial", ["缺口"], "q1", "existence"),
        ("none", [], "q2", "hedge"),
        ("none", [], "", "direct"),
        ("full", [], "q4", "direct"),
    ]


def test_parse_keeps_invalid_facet_judgments_and_rejects_bad_shapes() -> None:
    cases = [
        (_reply([{"facet_index": True, "coverage": "none", "quote": ""}]), 1, "index_mismatch"),
        (_reply(["不是对象"]), 1, "parse_failed"),
        ("[1, 2, 3]", 3, "parse_failed"),
        ('{"answers": "x"}', 1, "parse_failed"),
    ]
    for reply, count, reason in cases:
        rows, got = writer_mod._parse_answer_coverage(reply, count)
        assert rows is None and got == reason, (reply, reason)

    rows, reason = writer_mod._parse_answer_coverage(
        _reply([{
            "facet_index": 0,
            "coverage": "maybe",
            "unmet_slots": "缺口",
            "quote": "",
        }]),
        1,
    )
    assert reason == "" and rows == [("maybe", "缺口", "", "direct")]

    rows, reason = writer_mod._parse_answer_coverage(
        _reply([{"facet_index": 0, "quote": ""}]),
        1,
    )
    assert reason == "" and rows == [("", [], "", "direct")]


# ---------------------------------------------------------------- plan/70 修法二：加严命令与摘句留存


def test_hardened_prompt_has_sentence_once_and_no_dead_layers() -> None:
    suffix = "摘录必须与正文逐字一致，不得改写、删减、合并或调整语序。"
    assert writer_mod._ANSWER_COVERAGE_PROMPT.count(suffix) == 1
    anchor = "判“未回答”时 quote 留空。"
    assert writer_mod._ANSWER_COVERAGE_PROMPT.index(suffix) > writer_mod._ANSWER_COVERAGE_PROMPT.index(anchor)
    assert "先按方面原文列出待答信息位" in writer_mod._ANSWER_COVERAGE_PROMPT
    assert "只说计划、预计、拟实施安排、阶段性综述" in writer_mod._ANSWER_COVERAGE_PROMPT
    assert "如果方面本身就在问计划或预期" in writer_mod._ANSWER_COVERAGE_PROMPT
    assert '"unmet_slots": ["方面原文中未满足的连续片段"]' in writer_mod._ANSWER_COVERAGE_PROMPT
    assert "quote_satisfies_request" not in writer_mod._ANSWER_COVERAGE_PROMPT
    assert "示例" not in writer_mod._ANSWER_COVERAGE_PROMPT
    # plan/70 §3.1.1 规则 3/4 判定不加第 2、3 层：不实现、不留死代码
    assert not hasattr(writer_mod, "_ANSWER_QUOTE_SIM_THRESHOLD")
    assert not hasattr(writer_mod, "_ANSWER_QUOTE_RECHECK")


def test_prompt_does_not_have_lax_multipart_rule() -> None:
    """plan/71 第 4 步试过“多问句先看主问题”，回归把 2 个真没答翻成已答，已撤回。"""
    assert "先看它的主问题" not in writer_mod._ANSWER_COVERAGE_PROMPT
    assert "示例" not in writer_mod._ANSWER_COVERAGE_PROMPT


def test_check_answer_coverage_llm_keeps_raw_quotes_and_statuses() -> None:
    async def llm_call(prompt: str) -> str:
        assert prompt.startswith(writer_mod._ANSWER_COVERAGE_PROMPT)
        return json.dumps({"answers": [
            {"facet_index": 0, "coverage": "full", "unmet_slots": [],
             "basis": "direct", "quote": "报告里的原句。"},
            {"facet_index": 1, "coverage": "partial", "unmet_slots": ["乙部分"],
             "basis": "hedge", "quote": "报告里的原句。"},
            {"facet_index": 2, "coverage": "none", "unmet_slots": [],
             "basis": "absence", "quote": ""},
        ]}, ensure_ascii=False)

    body = "报告里的原句。别的内容。"
    statuses, meta = asyncio.run(
        writer_mod.check_answer_coverage_llm(
            "问题", ["甲部分和乙部分", "乙部分和丙部分", "丙部分"], body, llm_call
        )
    )
    assert statuses == ["answered", "answered", "missing"]
    assert (meta["source"], meta["error"]) == ("llm", "")
    assert meta["coverages"] == ["full", "partial", "none"]
    assert meta["unmet_slots"] == [[], ["乙部分"], []]
    assert meta["quotes"] == ["报告里的原句。", "报告里的原句。", ""]
    assert meta["bases"] == ["direct", "hedge", "absence"]


def test_meta_keeps_coverages_slots_quotes_and_bases_in_facet_order() -> None:
    async def llm_call(prompt: str) -> str:
        return json.dumps(
            {
                "answers": [
                    {
                        "facet_index": 2,
                        "coverage": "none",
                        "unmet_slots": [],
                        "basis": "absence",
                        "quote": "",
                    },
                    {
                        "facet_index": 0,
                        "coverage": "partial",
                        "unmet_slots": ["第三项"],
                        "basis": "direct",
                        "quote": "第一项已有结果。",
                    },
                    {
                        "facet_index": 1,
                        "coverage": "full",
                        "unmet_slots": [],
                        "basis": "existence",
                        "quote": "第二项已披露。",
                    },
                ]
            },
            ensure_ascii=False,
        )

    body = "第一项已有结果。第二项已披露。"
    statuses, meta = asyncio.run(
        writer_mod.check_answer_coverage_llm(
            "问题",
            ["第一项和第三项", "第二项", "第四项"],
            body,
            llm_call,
        )
    )
    assert statuses == ["answered", "answered", "missing"]
    assert meta["coverages"] == ["partial", "full", "none"]
    assert meta["unmet_slots"] == [["第三项"], [], []]
    assert meta["quotes"] == ["第一项已有结果。", "第二项已披露。", ""]
    assert meta["bases"] == ["direct", "existence", "absence"]


def test_check_answer_coverage_llm_failure_paths() -> None:
    async def bad_json(prompt: str) -> str:
        return "不是 JSON"

    async def empty(prompt: str) -> str:
        return ""

    async def boom(prompt: str) -> str:
        raise RuntimeError("连接断了")

    for fn, error in ((bad_json, "parse_failed"), (empty, "empty_response"), (boom, "RuntimeError")):
        statuses, meta = asyncio.run(
            writer_mod.check_answer_coverage_llm("q", ["甲"], "正文", fn)
        )
        assert statuses is None and meta["error"] == error
        assert meta["source"] == "fallback"
        assert meta["coverages"] == []
        assert meta["unmet_slots"] == []
