"""plan/69：答案覆盖检查 + 逐方面声明的异形夹具单测。

四组异形查询（无年份 / 无指标 / 开放式 / 多实体对比）走同一条核对路径，
证明机制只看"方面原文 × 报告正文"，不认年份、指标、实体、题型（AGENTS §0.5.7）。
每种情形都断言：报告正文逐字节不变、声明行只含方面原文和固定措辞、
账本里"判未答却没进声明"的方面数为 0。
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import asdict

import pytest

import gpt_researcher.context.research_context as research_context_mod
from gpt_researcher.config.variables.default import DEFAULT_CONFIG
from gpt_researcher.context.context_model import FacetStatus
from gpt_researcher.context.research_context import ResearchContext
from gpt_researcher.stages import report_writer as writer_mod
from gpt_researcher.stages.report_writer import ReportGenerator
from gpt_researcher.tools.model_gateway import ModelOutcome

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


def _slot(
    text: str,
    state: str,
    quote: str = "",
    kind: str = "direct",
    confirmation_required: bool = False,
    confirmation_quote: str = "",
) -> dict:
    return {
        "slot": text,
        "state": state,
        "quote": quote,
        "kind": kind,
        "confirmation_required": confirmation_required,
        "confirmation_quote": confirmation_quote,
    }


def _reply(answers: list[dict]) -> str:
    return json.dumps({"answers": answers}, ensure_ascii=False)


def _items_reply(*absences_lists: list[dict]) -> str:
    return json.dumps(
        {"items": [{"facet_index": i, "report_absences": list(items)} for i, items in enumerate(absences_lists)]},
        ensure_ascii=False,
    )


def _facet_slots(index: int, *slots: dict) -> dict:
    return {"facet_index": index, "slots": list(slots)}


def _answered(
    index: int,
    slot: str,
    quote: str,
    kind: str = "direct",
    confirmation_required: bool = False,
    confirmation_quote: str = "",
) -> dict:
    return _facet_slots(
        index,
        _slot(
            slot,
            "met",
            quote,
            kind,
            confirmation_required,
            confirmation_quote,
        ),
    )


def _missing(index: int, slot: str) -> dict:
    return _facet_slots(index, _slot(slot, "unmet"))


def _write(monkeypatch, researcher, body: str, llm_reply, timeout: bool = False) -> tuple[str, dict]:
    """走完整的 ReportGenerator.write_report；返回 (最终报告, 捕获到的模型调用参数)。"""
    captured: dict = {}

    async def _fake_generate(**kwargs):
        return body

    class _FakeGateway:
        def __init__(self, *args, **kwargs):
            pass

        async def text(self, tier, messages, **kwargs):
            call = {**kwargs, "messages": messages}
            prompt = str(messages[0].get("content") or "") if messages else ""
            if prompt.startswith(writer_mod._ANSWER_COVERAGE_PROMPT):
                captured["llm"] = call
            if isinstance(llm_reply, Exception):
                raise llm_reply
            if isinstance(llm_reply, dict):
                if prompt.startswith(writer_mod._REPORT_ABSENCE_PROMPT):
                    return ModelOutcome(ok=True, text=llm_reply.get("absence", ""))
                return ModelOutcome(ok=True, text=llm_reply.get("main", ""))
            return ModelOutcome(ok=True, text=llm_reply)

    async def _timeout(coro, timeout=None):
        captured["timeout"] = timeout
        coro.close()
        raise asyncio.TimeoutError()

    monkeypatch.setattr(writer_mod, "generate_report", _fake_generate)
    monkeypatch.setattr(writer_mod, "ModelGateway", _FakeGateway)
    if timeout:
        monkeypatch.setattr(asyncio, "wait_for", _timeout)

    async def _run() -> str:
        return await ReportGenerator(researcher).write_report()

    return asyncio.run(_run()), captured


def _declaration_lines(report: str) -> list[str]:
    assert HEADING in report, "应有声明小节"
    return [ln for ln in report.split(HEADING, 1)[1].splitlines() if ln.strip()]


def _assert_body_untouched(report: str, body: str, heading: str = HEADING) -> None:
    """声明小节之前的内容必须逐字节等于报告正文（只允许去掉正文末尾空白、补两个换行）。"""
    head = report.split(heading, 1)[0]
    assert head == body.rstrip() + "\n\n"


def _assert_no_missing_left_undeclared(researcher) -> None:
    """账本里判未答的方面，必须都在声明小节里有对应的一行；没判未答的不得出现。"""
    report = researcher._last_report
    lines = _declaration_lines(report)
    for facet in researcher.research_context.state.facets:
        expected_prefix = f"- {facet.text}：报告未回答"
        if facet.answer_status == "missing":
            assert any(line.startswith(expected_prefix) for line in lines), facet.text
        else:
            assert not any(line.startswith(expected_prefix) for line in lines), facet.text
        # 声明行只可能是“报告未回答（缺 …）”“未能确认报告是否回答”或已答的部分回答/资料未提供/确认行
        for line in lines:
            if facet.text in line:
                assert line.startswith(expected_prefix) or line.startswith(
                    f"- {facet.text}："
                ), line


def _run_shape(monkeypatch, shape: dict, llm_reply, timeout: bool = False, body: str | None = None, **flags):
    researcher = _make_researcher(shape, **flags)
    report, captured = _write(monkeypatch, researcher, body or shape["body"], llm_reply, timeout=timeout)
    researcher._last_report = report
    return researcher, report, captured


# ---------------------------------------------------------------- 四组异形 × 四种情形


def test_all_answered_has_no_declaration(monkeypatch) -> None:
    for name, shape in SHAPES.items():
        reply = _reply([
            _answered(i, shape["facets"][i], quote)
            for i, quote in enumerate(shape["quotes"])
        ])
        researcher, report, _ = _run_shape(monkeypatch, shape, reply)
        assert report == shape["body"], name          # 正文原样，无声明小节
        state = researcher.research_context.state
        assert [f.answer_status for f in state.facets] == ["answered"] * 3, name
        assert [f.answer_quote for f in state.facets] == shape["quotes"], name
        assert [f.answer_quote_raw for f in state.facets] == shape["quotes"], name
        assert [f.answer_verified_by for f in state.facets] == ["l1"] * 3, name
        assert state.answer_coverage_source == "llm" and state.answer_coverage_measured is True, name
        assert researcher.research_context.answer_coverage == 1.0, name


def test_partial_missing_lists_only_missing_in_order(monkeypatch, list_facets) -> None:
    for name, shape in SHAPES.items():
        reply = _reply([
            _answered(0, shape["facets"][0], shape["quotes"][0]),
            _answered(1, shape["facets"][1], shape["quotes"][1]),
            _missing(2, shape["facets"][2]),
        ])
        researcher, report, _ = _run_shape(monkeypatch, shape, reply)
        _assert_body_untouched(report, shape["body"])
        lines = _declaration_lines(report)
        assert lines == [f"- {shape['facets'][2]}：报告未回答"], name
        _assert_no_missing_left_undeclared(researcher)
        assert abs(researcher.research_context.answer_coverage - 2 / 3) < 1e-9, name


def test_missing_reported_in_facet_order(monkeypatch, list_facets) -> None:
    shape = SHAPES["多实体对比"]
    reply = _reply([
        _missing(0, shape["facets"][0]),
        _answered(1, shape["facets"][1], shape["quotes"][1]),
        _missing(2, shape["facets"][2]),
    ])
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
    reply = _reply([
        _answered(0, shape["facets"][0], shape["quotes"][0]),
        _missing(1, shape["facets"][1]),
        _missing(2, shape["facets"][2]),
    ])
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
        _reply([{"facet_index": i, "slots": []} for i in range(2)]): "count_mismatch",
        _reply([{"facet_index": i, "slots": []} for i in range(4)]): "count_mismatch",
        _reply([{"facet_index": 0, "slots": []}, {"facet_index": 0, "slots": []},
                {"facet_index": 2, "slots": []}]): "index_mismatch",
        _reply([{"facet_index": 0, "slots": []}, {"facet_index": 1, "slots": []},
                {"facet_index": 5, "slots": []}]): "index_mismatch",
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
        reply = _reply([
            _answered(0, shape["facets"][0], shape["quotes"][0]),
            _answered(1, shape["facets"][1], "这句不在报告里"),
            _missing(2, shape["facets"][2]),
        ])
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
        reply = _reply([
            _answered(0, shape["facets"][0], ""),
            _answered(1, shape["facets"][1], shape["quotes"][1]),
            _missing(2, shape["facets"][2]),
        ])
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
        reply = _reply([
            _missing(i, shape["facets"][i]) for i in range(3)
        ])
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
    reply = _reply([
        _answered(0, shape["facets"][0], shape["quotes"][0]),
        _missing(1, shape["facets"][1]),
        _missing(2, shape["facets"][2]),
    ])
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
    reply = _reply([
        _missing(0, shape["facets"][0]),
        _answered(1, shape["facets"][1], shape["quotes"][1]),
        _missing(2, shape["facets"][2]),
    ])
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
    reply = _reply([
        _missing(0, shape["facets"][0]),
        _answered(1, shape["facets"][1], shape["quotes"][1]),
        _missing(2, shape["facets"][2]),
    ])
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
    reply = _reply([
        _missing(0, shape["facets"][0]),
        _missing(1, shape["facets"][1]),
        _missing(2, shape["facets"][2]),
    ])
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


def test_record_facet_answers_saves_serializable_slots() -> None:
    ctx = ResearchContext(core_query="q")
    ctx.set_facets([FacetStatus(facet_id=1, text="甲乙丙丁")])
    slots = [
        _slot("甲乙", "met", "报告原句。"),
        _slot("丙丁", "unmet"),
    ]
    ctx.record_facet_answers([{
        "status": "answered",
        "quote": "报告原句。",
        "raw": "报告原句。",
        "verified_by": "l1",
        "slots": slots,
    }])
    assert asdict(ctx.state.facets[0])["slots"] == slots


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


# ---------------------------------------------------------------- plan/80：slot 聚合与校验


def _coverage_run(facet: str, body: str, slots: list[dict]):
    async def llm_call(prompt: str, purpose: str = "") -> str:
        if prompt.startswith(writer_mod._REPORT_ABSENCE_PROMPT):
            return _items_reply([])
        assert prompt.startswith(writer_mod._ANSWER_COVERAGE_PROMPT)
        return _reply([_facet_slots(0, *slots)])

    return asyncio.run(
        writer_mod.check_answer_coverage_llm("问题", [facet], body, llm_call)
    )


def _coverage_run_sequence(facet: str, body: str, first: list[dict], retry_reply: str):
    """第一次核对给 first，补齐请求给 retry_reply；返回 (statuses, meta, prompts)。"""
    prompts: list[str] = []

    async def llm_call(prompt: str, purpose: str = "") -> str:
        prompts.append(prompt)
        if prompt.startswith(writer_mod._ANSWER_SLOT_RETRY_PROMPT):
            return retry_reply
        if prompt.startswith(writer_mod._REPORT_ABSENCE_PROMPT):
            return _items_reply([])
        assert prompt.startswith(writer_mod._ANSWER_COVERAGE_PROMPT)
        return _reply([_facet_slots(0, *first)])

    statuses, meta = asyncio.run(
        writer_mod.check_answer_coverage_llm("问题", [facet], body, llm_call)
    )
    return statuses, meta, prompts


@pytest.mark.parametrize(
    ("states", "expected"),
    [
        (["met"], "answered"),
        (["met", "unmet"], "answered"),
        (["met", "unknown"], "answered"),
        (["met", "unmet", "unknown"], "answered"),
        (["unknown"], "unknown"),
        (["unmet"], "missing"),
    ],
)
def test_six_slot_aggregation_branches(states: list[str], expected: str) -> None:
    slots = [
        _slot(f"甲{'乙' if i == 0 else chr(0x4E00 + i)}", state)
        for i, state in enumerate(states)
    ]
    assert writer_mod._aggregate_answer_slots(slots) == expected


@pytest.mark.parametrize("kind", ["direct", "absence", "hedge", "existence"])
def test_kind_does_not_change_slot_aggregation(kind: str) -> None:
    statuses, meta = _coverage_run(
        "供应商情况",
        "供应商已经披露。",
        [_slot("供应商", "met", "供应商已经披露。", kind)],
    )
    assert statuses == ["answered"]
    assert meta["slot_errors"] == [""]
    assert meta["slots"][0][0]["kind"] == kind


def test_confirmation_defaults_and_legal_existence_confirmation() -> None:
    facet = "是否披露供应安排"
    body = "公开资料尚未确认供应安排，仍需进一步核实。"
    default_statuses, default_meta = _coverage_run(
        facet,
        body,
        [{
            "slot": "供应安排",
            "state": "met",
            "quote": "公开资料尚未确认供应安排，仍需进一步核实。",
            "kind": "existence",
        }],
    )
    assert default_statuses == ["answered"]
    assert default_meta["slots"][0][0]["confirmation_required"] is False
    assert default_meta["slots"][0][0]["confirmation_quote"] == ""

    statuses, meta = _coverage_run(
        facet,
        body,
        [_slot(
            "供应安排",
            "met",
            "公开资料尚未确认供应安排，仍需进一步核实。",
            "existence",
            True,
            "公开资料尚未确认供应安排，仍需进一步核实。",
        )],
    )
    assert statuses == ["answered"]
    assert meta["slot_errors"] == [""]


@pytest.mark.parametrize(
    ("slots", "error"),
    [
        ([], "empty_slots"),
        ([_slot("甲", "unmet")], "slot_too_short"),
        ([_slot("戊己", "unmet")], "slot_not_in_facet"),
        ([_slot("甲乙", "unmet"), _slot("甲 乙", "unmet")], "duplicate_slot"),
        ([_slot("甲乙丙", "met", "")], "met_quote_invalid"),
        ([_slot("甲乙丙", "met", "报告外的原句")], "met_quote_invalid"),
        ([_slot("甲乙丙", "unmet", "不应有原句")], "unmet_quote_not_empty"),
        ([_slot("甲乙丙", "unknown", "报告外的原句")], "unknown_quote_invalid"),
        ([_slot("甲乙丙", "met", "报告原句。", "bad")], "kind_invalid"),
        ([_slot("甲乙丙", "bad", "")], "state_invalid"),
        ([{"slot": "甲乙丙", "state": "unmet", "quote": ""}], "slot_field_invalid"),
    ],
)
def test_illegal_slot_fields_make_whole_facet_unknown(
    slots: list[dict], error: str
) -> None:
    statuses, meta = _coverage_run("甲乙丙", "报告原句。", slots)
    assert statuses == ["unknown"]
    assert meta["slot_errors"] == [error]


def test_more_than_eight_slots_unknown_without_truncation() -> None:
    facet = "甲乙丙丁戊己庚辛壬癸"
    slots = [_slot(char * 2, "unmet") for char in facet[:9]]
    statuses, meta = _coverage_run(facet, "报告正文。", slots)
    assert statuses == ["unknown"]
    assert meta["slot_errors"] == ["slots_over_limit"]
    assert len(meta["slots"][0]) == 9


@pytest.mark.parametrize(
    ("slots", "error"),
    [
        ([_slot("甲乙丙", "met", "报告原句。", "direct", True, "报告原句。")],
         "confirmation_state_invalid"),
        ([_slot("甲乙丙", "unmet", "", "direct", False, "报告原句。")],
         "unexpected_confirmation_quote"),
        ([_slot("甲乙丙", "met", "报告原句。", "existence", True, "另一句")],
         "confirmation_quote_invalid"),
        ([_slot("甲乙丙", "met", "报告原句。", "existence", "true", "报告原句。")],
         "confirmation_required_invalid"),
    ],
)
def test_illegal_confirmation_fields_make_whole_facet_unknown(
    slots: list[dict], error: str
) -> None:
    statuses, meta = _coverage_run("甲乙丙", "报告原句。", slots)
    assert statuses == ["unknown"]
    assert meta["slot_errors"] == [error]


def test_coverage_partial_with_met_slot_is_answered_with_uncovered_segments() -> None:
    """plan/82：有 met 信息位、只是覆盖不全时，不再整条作废，记部分回答。"""
    statuses, meta = _coverage_run(
        "原料来源以及质检流程是否完整",
        "已披露原料来源。",
        [_slot("原料来源", "met", "已披露原料来源。")],
    )
    assert statuses == ["answered"]
    assert meta["slot_errors"] == [""]
    assert meta["uncovered_segments"] == [["质检流程完整"]]
    assert meta["retry"]["attempted"] is True


def test_coverage_without_met_slot_stays_unknown_and_no_retry() -> None:
    statuses, meta = _coverage_run(
        "原料来源以及质检流程是否完整",
        "报告正文没有相关内容。",
        [_slot("原料来源", "unmet")],
    )
    assert statuses == ["unknown"]
    assert meta["slot_errors"] == ["coverage_incomplete"]
    assert meta["retry"]["attempted"] is False


def test_retry_fills_missing_segment_and_reaches_full_coverage() -> None:
    statuses, meta, prompts = _coverage_run_sequence(
        "原料来源以及质检流程是否完整",
        "已披露原料来源。质检流程已经公开。",
        [_slot("原料来源", "met", "已披露原料来源。")],
        _reply([_facet_slots(0, _slot("质检流程", "met", "质检流程已经公开。"))]),
    )
    assert statuses == ["answered"]
    assert meta["slot_errors"] == [""]
    assert meta["uncovered_segments"] == [[]]
    assert meta["retry"] == {
        "attempted": True,
        "facets": 1,
        "seconds": meta["retry"]["seconds"],
        "error": "",
        "accepted": 1,
    }
    logical = [p for p in prompts if not p.startswith(writer_mod._REPORT_ABSENCE_PROMPT)]
    assert len(logical) == 2
    assert logical[1].startswith(writer_mod._ANSWER_SLOT_RETRY_PROMPT)


def test_retry_still_incomplete_keeps_partial_with_named_segment() -> None:
    statuses, meta, _ = _coverage_run_sequence(
        "原料来源以及质检流程是否完整",
        "已披露原料来源。",
        [_slot("原料来源", "met", "已披露原料来源。")],
        _reply([_facet_slots(0)]),
    )
    assert statuses == ["answered"]
    assert meta["uncovered_segments"] == [["质检流程完整"]]
    assert meta["retry"]["attempted"] is True


def test_retry_bad_item_is_dropped_without_discarding_the_facet() -> None:
    statuses, meta, _ = _coverage_run_sequence(
        "原料来源以及质检流程是否完整",
        "已披露原料来源。",
        [_slot("原料来源", "met", "已披露原料来源。")],
        _reply([_facet_slots(0, _slot("不在方面原文里的片段", "met", "已披露原料来源。"))]),
    )
    assert statuses == ["answered"]
    assert meta["uncovered_segments"] == [["质检流程完整"]]
    assert meta["retry"]["accepted"] == 0


def test_retry_timeout_keeps_partial_and_does_not_raise() -> None:
    async def llm_call(prompt: str, purpose: str = "") -> str:
        if prompt.startswith(writer_mod._ANSWER_SLOT_RETRY_PROMPT):
            raise asyncio.TimeoutError()
        if prompt.startswith(writer_mod._REPORT_ABSENCE_PROMPT):
            return _items_reply([])
        return _reply([_facet_slots(0, _slot("原料来源", "met", "已披露原料来源。"))])

    statuses, meta = asyncio.run(
        writer_mod.check_answer_coverage_llm(
            "问题", ["原料来源以及质检流程是否完整"], "已披露原料来源。", llm_call
        )
    )
    assert statuses == ["answered"]
    assert meta["uncovered_segments"] == [["质检流程完整"]]
    assert meta["retry"]["attempted"] is True
    assert meta["retry"]["error"] == "TimeoutError"


def test_retry_merge_over_eight_slots_keeps_by_coverage_without_discarding_facet() -> None:
    facet = "甲乙、丙丁、戊己、庚辛、壬癸、子丑、寅卯、辰巳、午未、申酉"
    segments = [part for part in facet.split("、")]
    first = [_slot(segments[i], "met", "报告原句。") if i == 0 else _slot(segments[i], "unmet") for i in range(8)]
    retry = [_slot("午未", "unmet"), _slot("申酉", "unmet")]
    statuses, meta, _ = _coverage_run_sequence(
        facet,
        "报告原句。",
        first,
        _reply([_facet_slots(0, *retry)]),
    )
    assert statuses == ["answered"]
    assert len(meta["slots"][0]) == 8
    assert meta["slot_errors"] == [""]
    assert meta["uncovered_segments"] and meta["uncovered_segments"][0]


def test_no_retry_when_coverage_is_complete() -> None:
    statuses, meta = _coverage_run(
        "原料来源",
        "已披露原料来源。",
        [_slot("原料来源", "met", "已披露原料来源。")],
    )
    assert statuses == ["answered"]
    assert meta["retry"]["attempted"] is False


def test_partial_marker_names_restored_uncovered_segment() -> None:
    facet = FacetStatus(
        facet_id=1,
        text="原料来源以及质检流程是否完整",
        answer_status="answered",
        slots=[_slot("原料来源", "met", "已披露原料来源。")],
        uncovered_segments=["质检流程"],
    )
    ctx = ResearchContext.__new__(ResearchContext)
    marker = ctx._partial_answer_marker(facet)
    assert marker.startswith("部分回答")
    assert "质检流程" in marker


def test_coverage_splits_connectors_and_strips_question_tokens() -> None:
    assert writer_mod._coverage_residual_segments(
        "参与和共享以及技术方案",
        [_slot("参与", "unmet"), _slot("共享", "unmet")],
    ) == ["技术方案"]
    assert writer_mod._coverage_residual_segments(
        "怎样的部署方式",
        [_slot("部署方式", "unmet")],
    ) == []
    assert writer_mod._coverage_residual_segments(
        "参与和共享资料",
        [_slot("参与", "unmet"), _slot("共享资料", "unmet")],
    ) == []


def test_coverage_accepts_sv301_time_and_source_segments() -> None:
    facet = "蓝湾微芯旗舰芯片项目最近一次公开进展的发布时间和信息来源是什么？"
    assert writer_mod._coverage_residual_segments(
        facet,
        [_slot("发布时间", "unmet"), _slot("信息来源", "unmet")],
    ) == []


def test_coverage_accepts_sv310_quoted_information_slot() -> None:
    facet = "骏驰租车“最近”的状况对应哪个时间范围？"
    assert writer_mod._coverage_residual_segments(
        facet,
        [_slot("“最近”的状况对应哪个时间范围", "unmet")],
    ) == []


@pytest.mark.parametrize(
    "decorated_slot",
    [
        '"发布时间"',
        "（发布时间）",
        "《发布时间》",
        "—发布时间—",
        "发布时间·",
        "发布时间……",
    ],
)
def test_coverage_strips_decorative_punctuation(decorated_slot: str) -> None:
    assert writer_mod._coverage_residual_segments(
        decorated_slot,
        [_slot("发布时间", "unmet")],
    ) == []


def test_coverage_strips_trailing_ascii_question_mark_from_slot() -> None:
    assert writer_mod._coverage_residual_segments(
        "发布时间？",
        [_slot("发布时间?", "unmet")],
    ) == []


def test_coverage_strips_trailing_fullwidth_question_mark_from_slot() -> None:
    assert writer_mod._coverage_residual_segments(
        "发布时间？",
        [_slot("发布时间？", "unmet")],
    ) == []


def test_source_slot_with_unmet_time_is_not_coverage_incomplete() -> None:
    facet = "蓝湾微芯旗舰芯片项目最近一次公开进展的发布时间和信息来源是什么？"
    statuses, meta = _coverage_run(
        facet,
        "公司公告披露了该项目的进展。",
        [
            _slot("发布时间", "unmet"),
            _slot("信息来源", "met", "公司公告披露了该项目的进展。"),
        ],
    )
    assert statuses == ["answered"]
    assert meta["slot_errors"] == [""]


def test_time_slot_with_unmet_source_is_not_coverage_incomplete() -> None:
    facet = "蓝湾微芯旗舰芯片项目最近一次公开进展的发布时间和信息来源是什么？"
    statuses, meta = _coverage_run(
        facet,
        "该进展的发布时间为上个月。",
        [
            _slot("发布时间", "met", "该进展的发布时间为上个月。"),
            _slot("信息来源", "unmet"),
        ],
    )
    assert statuses == ["answered"]
    assert meta["slot_errors"] == [""]


def test_coverage_rejects_pf01_when_third_point_is_missing() -> None:
    assert writer_mod._coverage_residual_segments(
        "候选区域采用怎样的开放规则，临时访客如何登记，以及异常时由谁停用？",
        [_slot("开放规则", "unmet"), _slot("临时访客", "unmet")],
    ) == ["异常时停用"]


def test_coverage_rejects_sv303_when_investment_is_missing() -> None:
    assert writer_mod._coverage_residual_segments(
        "澄江水务智慧水务项目当前处于哪个建设阶段，总体完成比例和投资完成情况如何？",
        [_slot("建设阶段", "unmet"), _slot("总体完成比例", "unmet")],
    ) == ["投资完成情况"]


def test_coverage_rejects_sv311_when_screening_is_missing() -> None:
    assert writer_mod._coverage_residual_segments(
        "望舒影业出品的电影《潮汐来客》的累计票房及后续排片表现如何？",
        [_slot("累计票房", "unmet")],
    ) == ["后续排片表现"]


def test_coverage_accepts_pd12_single_slot() -> None:
    assert writer_mod._coverage_residual_segments(
        "蒲湾绳索工坊是否提供断股检测服务？",
        [_slot("断股检测服务", "unmet")],
    ) == []


def test_coverage_accepts_pd12_question_slot() -> None:
    assert writer_mod._coverage_residual_segments(
        "蒲湾绳索工坊是否提供断股检测服务？",
        [_slot("是否提供断股检测服务？", "unmet")],
    ) == []


@pytest.mark.parametrize(
    ("shape", "facet", "slots"),
    [
        (
            "无年份",
            "核心原料来自哪些地区",
            [_slot("核心原料", "unmet")],
        ),
        (
            "无指标",
            "创始人的专业背景是什么",
            [_slot("创始人的专业背景", "unmet")],
        ),
        (
            "开放式",
            "项目的长期价值体现在哪些方面",
            [_slot("长期价值", "unmet")],
        ),
        (
            "多实体对比",
            "两个方案各自适合什么团队",
            [_slot("两个方案", "unmet"), _slot("团队", "unmet")],
        ),
    ],
)
def test_coverage_shape_independent_segments(
    shape: str, facet: str, slots: list[dict]
) -> None:
    assert writer_mod._coverage_residual_segments(facet, slots) == [], shape


def test_coverage_known_boundary_same_segment_multiple_bits_can_be_missed() -> None:
    """已知边界：无分隔符的同一片段含多个信息位时，只触及一个也可能漏检。"""
    assert writer_mod._coverage_residual_segments(
        "发布时间来源",
        [_slot("发布时间", "unmet")],
    ) == []


def test_coverage_known_boundary_subject_only_slot_can_pass() -> None:
    """已知漏检：只给主语 slot 时，同一片段内的信息位仍可能漏检。"""
    assert writer_mod._coverage_residual_segments(
        "骏驰租车“最近”的状况对应哪个时间范围？",
        [_slot("骏驰租车", "unmet")],
    ) == []


# ---------------------------------------------------------------- 解析与异常


def test_parse_accepts_out_of_order_slot_indexes_and_code_fence() -> None:
    reply = "```json\n" + _reply([
        _facet_slots(2, _slot("丙丁", "unmet")),
        _facet_slots(0, _slot("甲乙", "met", "原句")),
        _facet_slots(1, _slot("乙丙", "unknown")),
    ]) + "\n```"
    rows, reason = writer_mod._parse_answer_coverage(reply, 3)
    assert reason == ""
    assert [row["facet_index"] for row in rows] == [0, 1, 2]
    assert rows[0]["slots"][0]["state"] == "met"
    assert rows[2]["slots"][0]["state"] == "unmet"


def test_parse_rejects_bad_top_level_shapes_and_indexes() -> None:
    cases = [
        (_reply([{"facet_index": True, "slots": []}]), 1, "index_mismatch"),
        (_reply(["不是对象"]), 1, "parse_failed"),
        ("[1, 2, 3]", 3, "parse_failed"),
        ('{"answers": "x"}', 1, "parse_failed"),
    ]
    for reply, count, reason in cases:
        rows, got = writer_mod._parse_answer_coverage(reply, count)
        assert rows is None and got == reason, (reply, reason)


def test_missing_slots_field_only_unknowns_that_facet() -> None:
    async def llm_call(prompt: str, purpose: str = "") -> str:
        if prompt.startswith(writer_mod._REPORT_ABSENCE_PROMPT):
            return _items_reply([], [])
        return _reply([
            {"facet_index": 0},
            _facet_slots(1, _slot("乙丙", "unmet")),
        ])

    statuses, meta = asyncio.run(
        writer_mod.check_answer_coverage_llm("问题", ["甲乙", "乙丙"], "正文", llm_call)
    )
    assert statuses == ["unknown", "missing"]
    assert meta["slot_errors"] == ["slots_not_list", ""]


# ---------------------------------------------------------------- 声明与确认合并


def test_partial_answer_slots_merge_into_one_declaration_line() -> None:
    ctx = ResearchContext(core_query="q")
    ctx.set_facets([
        FacetStatus(
            facet_id=1,
            text="甲乙丙丁戊己",
            covered_by=[1],
            status="covered",
        )
    ])
    ctx.record_facet_answers([{
        "status": "answered",
        "quote": "报告命中甲乙。",
        "raw": "报告命中甲乙。",
        "verified_by": "l1",
        "slots": [
            _slot("甲乙", "met", "报告命中甲乙。"),
            _slot("丙丁", "unmet"),
            _slot("戊己", "unknown"),
        ],
    }])
    ctx.record_answer_coverage_meta(source="llm", measured=True, seconds=1.0, error="")
    declaration = ctx.coverage_declaration()
    assert declaration.count("甲乙丙丁戊己：部分回答") == 1
    assert "缺 丙丁；未确认 戊己" in declaration
    assert "报告未回答" not in declaration


def test_confirmations_merge_by_facet_into_separate_section() -> None:
    ctx = ResearchContext(core_query="q")
    ctx.set_facets([
        FacetStatus(
            facet_id=1,
            text="甲是否披露乙是否披露",
            covered_by=[1],
            status="covered",
        )
    ])
    ctx.record_facet_answers([{
        "status": "answered",
        "quote": "甲公开资料尚未确认。",
        "raw": "甲公开资料尚未确认。",
        "verified_by": "l1",
        "slots": [
            _slot(
                "甲是否披露", "met", "甲公开资料尚未确认。", "existence",
                True, "甲公开资料尚未确认。",
            ),
            _slot(
                "乙是否披露", "met", "乙公开资料尚未确认。", "existence",
                True, "乙公开资料尚未确认。",
            ),
        ],
    }])
    ctx.record_answer_coverage_meta(source="llm", measured=True, seconds=1.0, error="")
    declaration = ctx.coverage_declaration()
    assert declaration.count("甲是否披露乙是否披露：公开资料尚未确认") == 1
    assert declaration.count("## 需要确认的信息") == 1
    assert "原文：甲公开资料尚未确认；乙公开资料尚未确认。" in declaration
    assert "## 未覆盖/未完成方面" not in declaration


def test_no_confirmation_section_without_legal_confirmation() -> None:
    ctx = ResearchContext(core_query="q")
    ctx.set_facets([
        FacetStatus(facet_id=1, text="甲乙", covered_by=[1], status="covered")
    ])
    ctx.record_facet_answers([{
        "status": "answered",
        "quote": "报告原句。",
        "raw": "报告原句。",
        "verified_by": "l1",
        "slots": [_slot("甲乙", "met", "报告原句。")],
    }])
    assert ctx.coverage_declaration() == ""


def test_write_report_appends_partial_declaration_once(monkeypatch) -> None:
    shape = {
        "query": "甲乙丙丁戊己分别如何",
        "facets": ["甲乙丙丁戊己"],
        "body": "报告命中甲乙。",
    }
    researcher = _make_researcher(shape)
    reply = _reply([
        _facet_slots(
            0,
            _slot("甲乙", "met", "报告命中甲乙。"),
            _slot("丙丁", "unmet"),
            _slot("戊己", "unknown"),
        )
    ])
    report, _ = _write(monkeypatch, researcher, shape["body"], reply)
    assert _declaration_lines(report) == [
        "- 甲乙丙丁戊己：部分回答，缺 丙丁；未确认 戊己"
    ]


def test_write_report_appends_confirmation_once(monkeypatch) -> None:
    body = "公开资料尚未确认供应安排，仍需进一步核实。"
    shape = {
        "query": "是否披露供应安排",
        "facets": ["是否披露供应安排"],
        "body": body,
    }
    researcher = _make_researcher(shape)
    reply = _reply([
        _answered(
            0,
            "供应安排",
            body,
            "existence",
            True,
            body,
        )
    ])
    report, _ = _write(monkeypatch, researcher, body, reply)
    assert report == (
        body.rstrip()
        + "\n\n## 需要确认的信息\n\n"
        + f"- 是否披露供应安排：公开资料尚未确认（供应安排），需进一步核实。原文：{body}\n"
    )


# ---------------------------------------------------------------- plan/70 修法二：加严命令与摘句留存


def test_hardened_prompt_has_sentence_once_and_no_dead_layers() -> None:
    suffix = "摘录必须与正文逐字一致，不得改写、删减、合并或调整语序。"
    assert writer_mod._ANSWER_COVERAGE_PROMPT.count(suffix) == 1
    anchor = "判“未回答”时 quote 留空。"
    assert writer_mod._ANSWER_COVERAGE_PROMPT.index(suffix) > writer_mod._ANSWER_COVERAGE_PROMPT.index(anchor)
    assert "示例" not in writer_mod._ANSWER_COVERAGE_PROMPT
    # plan/70 §3.1.1 规则 3/4 判定不加第 2、3 层：不实现、不留死代码
    assert not hasattr(writer_mod, "_ANSWER_QUOTE_SIM_THRESHOLD")
    assert not hasattr(writer_mod, "_ANSWER_QUOTE_RECHECK")


def test_prompt_does_not_have_lax_multipart_rule() -> None:
    """plan/71 第 4 步试过“多问句先看主问题”，回归把 2 个真没答翻成已答，已撤回。"""
    assert "先看它的主问题" not in writer_mod._ANSWER_COVERAGE_PROMPT
    assert "示例" not in writer_mod._ANSWER_COVERAGE_PROMPT


def test_check_answer_coverage_llm_keeps_raw_quotes_and_statuses() -> None:
    async def llm_call(prompt: str, purpose: str = "") -> str:
        if prompt.startswith(writer_mod._REPORT_ABSENCE_PROMPT):
            return _items_reply([], [], [])
        assert prompt.startswith(writer_mod._ANSWER_COVERAGE_PROMPT)
        return _reply([
            _facet_slots(0, _slot("甲乙", "met", "报告里的原句。")),
            _facet_slots(1, _slot("乙丙", "met", "改写过的句子。")),
            _facet_slots(2, _slot("丙丁", "unmet")),
        ])

    body = "报告里的原句。别的内容。"
    statuses, meta = asyncio.run(
        writer_mod.check_answer_coverage_llm(
            "问题", ["甲乙", "乙丙", "丙丁"], body, llm_call
        )
    )
    assert statuses == ["answered", "unknown", "missing"]
    assert (meta["source"], meta["error"]) == ("llm", "")
    assert meta["quotes"] == ["报告里的原句。", "改写过的句子。", ""]
    assert meta["slot_errors"] == ["", "met_quote_invalid", ""]


def test_check_answer_coverage_llm_failure_paths() -> None:
    async def bad_json(prompt: str, purpose: str = "") -> str:
        return "不是 JSON"

    async def empty(prompt: str, purpose: str = "") -> str:
        return ""

    async def boom(prompt: str, purpose: str = "") -> str:
        raise RuntimeError("连接断了")

    for fn, error in ((bad_json, "parse_failed"), (empty, "empty_response"), (boom, "RuntimeError")):
        statuses, meta = asyncio.run(
            writer_mod.check_answer_coverage_llm("q", ["甲"], "正文", fn)
        )
        assert statuses is None and meta["error"] == error
        assert meta["source"] == "fallback"


# ---------------------------------------------------------------- plan/86：报告说资料没有算交代

ABSENCE_HEADING = "## 资料未提供"


def test_absence_slot_counts_as_answered() -> None:
    statuses, meta = _coverage_run(
        "原料来源",
        "资料没有说明原料来源。",
        [_slot("原料来源", "met", "资料没有说明原料来源。", kind="absence")],
    )
    assert statuses == ["answered"]
    assert meta["slot_errors"] == [""]


def test_absence_quote_must_be_in_report() -> None:
    statuses, meta = _coverage_run(
        "原料来源",
        "报告没有这句话。",
        [_slot("原料来源", "met", "资料没有说明原料来源。", kind="absence")],
    )
    assert statuses == ["unknown"]
    assert meta["slot_errors"] == ["met_quote_invalid"]


def test_absence_facet_listed_in_absence_section_with_quote(monkeypatch, list_facets) -> None:
    shape = {
        "query": "原料来源和供应商数量分别是什么？",
        "facets": ["原料来源", "供应商数量"],
        "body": "资料没有说明原料来源。\n\n目前共有 3 家供应商。",
        "quotes": ["目前共有 3 家供应商。"],
    }
    reply = _reply([
        _facet_slots(0, _slot("原料来源", "met", "资料没有说明原料来源。", kind="absence")),
        _answered(1, "供应商数量", "目前共有 3 家供应商。"),
    ])
    researcher, report, _ = _run_shape(monkeypatch, shape, reply)
    assert [f.answer_status for f in researcher.research_context.state.facets] == ["answered", "answered"]
    assert ABSENCE_HEADING in report
    block = report.split(ABSENCE_HEADING, 1)[1]
    assert "- 原料来源：资料未提供。原文：资料没有说明原料来源。" in block
    assert "供应商数量" not in block.split("## ", 1)[0]
    _assert_body_untouched(report, shape["body"], heading=ABSENCE_HEADING)


def test_no_absence_section_when_no_absence_slots(monkeypatch, list_facets) -> None:
    shape = SHAPES["无指标"]
    reply = _reply([_answered(i, shape["facets"][i], quote) for i, quote in enumerate(shape["quotes"])])
    _, report, _ = _run_shape(monkeypatch, shape, reply)
    assert ABSENCE_HEADING not in report


def test_mixed_direct_and_absence_slots_keep_absence_line(monkeypatch, list_facets) -> None:
    shape = {
        "query": "原料来源和质检流程分别是什么？",
        "facets": ["原料来源以及质检流程"],
        "body": "原料来自东北。资料没有说明质检流程。",
        "quotes": ["原料来自东北。"],
    }
    reply = _reply([
        _facet_slots(
            0,
            _slot("原料来源", "met", "原料来自东北。"),
            _slot("质检流程", "met", "资料没有说明质检流程。", kind="absence"),
        )
    ])
    researcher, report, _ = _run_shape(monkeypatch, shape, reply)
    assert researcher.research_context.state.facets[0].answer_status == "answered"
    assert ABSENCE_HEADING in report and "资料没有说明质检流程。" in report
    # 这份正文里没有“未覆盖/未完成方面”小节（没有 unmet/unknown），第一小节就是“资料未提供”
    head = report.split(ABSENCE_HEADING, 1)[0]
    assert head == shape["body"].rstrip() + "\n\n"


def test_existence_confirmation_stays_in_confirmation_section(monkeypatch, list_facets) -> None:
    quote = "资料尚未确认防潮剂种类，需要进一步核实。"
    shape = {
        "query": "是否披露了防潮剂种类？",
        "facets": ["是否披露防潮剂种类"],
        "body": quote,
        "quotes": [quote],
    }
    reply = _reply([
        _answered(0, "是否披露防潮剂种类", quote, kind="existence",
                  confirmation_required=True, confirmation_quote=quote)
    ])
    _, report, _ = _run_shape(monkeypatch, shape, reply)
    assert "## 需要确认的信息" in report
    assert ABSENCE_HEADING not in report


def test_retry_absence_slot_fills_residual() -> None:
    statuses, meta, _ = _coverage_run_sequence(
        "原料来源以及质检流程是否完整",
        "已披露原料来源。资料没有说明质检流程。",
        [_slot("原料来源", "met", "已披露原料来源。")],
        _reply([_facet_slots(0, _slot("质检流程", "met", "资料没有说明质检流程。", kind="absence"))]),
    )
    assert statuses == ["answered"]
    assert meta["uncovered_segments"] == [[]]
    assert meta["retry"]["accepted"] == 1


@pytest.mark.parametrize("name", list(SHAPES))
def test_absence_rule_is_shape_agnostic(monkeypatch, list_facets, name) -> None:
    shape = SHAPES[name]
    absence_quote = "资料没有说明这一项。"
    body = shape["body"] + "\n\n" + absence_quote

    reply = _reply([
        _facet_slots(0, _slot(shape["facets"][0], "met", absence_quote, kind="absence")),
        _answered(1, shape["facets"][1], shape["quotes"][1]),
        _missing(2, shape["facets"][2]),
    ])
    researcher, report, _ = _run_shape(monkeypatch, shape, reply, body=body)
    assert ABSENCE_HEADING in report, name
    assert f"- {shape['facets'][0]}：资料未提供。原文：{absence_quote}" in report, name
    assert researcher.research_context.answer_coverage == pytest.approx(2 / 3), name
    _assert_body_untouched(report, body)


# ---------------------------------------------------------------- plan/87：引句展示清洗

CLEAN_QUOTE = research_context_mod._clean_quote_for_display
CONFIRM_HEADING = "## 需要确认的信息"


def test_clean_quote_strips_markdown_and_keeps_words() -> None:
    raw = "因此，**“草绳通常几卷一箱”在现有资料中没有答案**。"
    assert CLEAN_QUOTE(raw) == "因此，“草绳通常几卷一箱”在现有资料中没有答案。"


def test_clean_quote_keeps_numeric_citation_and_drops_url() -> None:
    raw = "现有材料没有提供开放时段（[2](http://x/doc)；[3](http://y)）。"
    assert CLEAN_QUOTE(raw) == "现有材料没有提供开放时段（[2]；[3]）。"


def test_clean_quote_drops_doc_links_and_empty_parens() -> None:
    raw = "答复摘记写道（n.d.-a，[E1](http://z)）。"
    assert CLEAN_QUOTE(raw) == "答复摘记写道（n.d.-a）。"


def test_clean_quote_converts_table_row_and_collapses_newlines() -> None:
    assert CLEAN_QUOTE("| 课程分级 | 资料没有说明 |") == "课程分级 资料没有说明"
    assert CLEAN_QUOTE("第一句。\n\n第二句。") == "第一句。 第二句。"


def test_clean_quote_is_idempotent_and_adds_no_characters() -> None:
    raw = "**结论**：[1](http://x) 无法确认。\n"
    once = CLEAN_QUOTE(raw)
    assert CLEAN_QUOTE(once) == once
    iterator = iter(raw)
    assert all(char in iterator for char in once if not char.isspace())


def test_absence_section_prints_clean_quote_and_keeps_raw_in_ledger(monkeypatch, list_facets) -> None:
    raw = "所以，**标本柜使用什么防潮剂无法从现有材料确认**。"
    shape = {
        "query": "标本柜使用什么防潮剂？",
        "facets": ["标本柜使用什么防潮剂"],
        "body": raw,
        "quotes": [raw],
    }
    reply = _reply([
        _facet_slots(0, _slot("标本柜使用什么防潮剂", "met", raw, kind="absence")),
    ])
    researcher, report, _ = _run_shape(monkeypatch, shape, reply)
    section = report.split(ABSENCE_HEADING, 1)[1]
    assert "**" not in section
    assert "所以，标本柜使用什么防潮剂无法从现有材料确认。" in section
    assert researcher.research_context.state.facets[0].slots[0]["quote"] == raw


def test_confirmation_section_prints_clean_quote(monkeypatch, list_facets) -> None:
    raw = "**证据不足，无法判定** [1](http://x)。"
    shape = {
        "query": "是否允许押证件外借标本？",
        "facets": ["是否允许押证件外借标本"],
        "body": raw,
        "quotes": [raw],
    }
    reply = _reply([
        _answered(0, "是否允许押证件外借标本", raw, kind="existence",
                  confirmation_required=True, confirmation_quote=raw),
    ])
    researcher, report, _ = _run_shape(monkeypatch, shape, reply)
    section = report.split(CONFIRM_HEADING, 1)[1]
    assert "**" not in section and "](http" not in section
    assert "证据不足，无法判定 [1]。" in section
    assert researcher.research_context.state.facets[0].slots[0]["quote"] == raw


def test_multiple_display_quotes_join_with_one_final_period(monkeypatch, list_facets) -> None:
    q1 = "资料没有说明原料来源。"
    q2 = "资料没有说明质检流程。"
    shape = {
        "query": "原料来源和质检流程分别是什么？",
        "facets": ["原料来源以及质检流程"],
        "body": q1 + "\n\n" + q2,
        "quotes": [q1, q2],
    }
    reply = _reply([
        _facet_slots(
            0,
            _slot("原料来源", "met", q1, kind="absence"),
            _slot("质检流程", "met", q2, kind="absence"),
        )
    ])
    _, report, _ = _run_shape(monkeypatch, shape, reply)
    line = [text for text in report.split(ABSENCE_HEADING, 1)[1].splitlines() if text.strip().startswith("- ")][0]
    quotes_part = line.split("原文：", 1)[1]
    assert "；" in quotes_part and "。；" not in quotes_part
    assert quotes_part.rstrip().endswith("。")
    assert quotes_part.count("。") == 1


# ---------------------------------------------------------------- plan/88：方面内事实清单

def test_missing_facet_names_all_facts(monkeypatch, list_facets) -> None:
    facet = "原料来源以及质检流程"
    shape = {"query": "原料来源和质检流程分别是什么？", "facets": [facet], "body": "报告没有相关内容。", "quotes": []}
    reply = _reply([
        _facet_slots(0, _slot("原料来源", "unmet"), _slot("质检流程", "unmet"))
    ])
    _, report, _ = _run_shape(monkeypatch, shape, reply)
    line = [ln for ln in _declaration_lines(report) if ln.strip()][0]
    assert line == f"- {facet}：报告未回答（缺 原料来源、质检流程）"
    assert line.startswith(f"- {facet}：")


def test_partial_facet_names_missing_facts_in_order(monkeypatch, list_facets) -> None:
    facet = "原料来源、质检流程以及供应商数量"
    body = "原料来自东北。"
    shape = {"query": "原料、质检和供应商分别是什么？", "facets": [facet], "body": body, "quotes": [body]}
    reply = _reply([
        _facet_slots(
            0,
            _slot("原料来源", "met", body),
            _slot("质检流程", "unmet"),
            _slot("供应商数量", "unmet"),
        )
    ])
    _, report, _ = _run_shape(monkeypatch, shape, reply)
    line = [ln for ln in _declaration_lines(report) if ln.strip()][0]
    assert "部分回答，缺 质检流程、供应商数量" in line


def test_absence_line_names_absence_facts(monkeypatch, list_facets) -> None:
    facet = "原料来源以及质检流程"
    q1, q2 = "资料没有说明原料来源。", "资料没有说明质检流程。"
    shape = {"query": "原料和质检分别是什么？", "facets": [facet], "body": q1 + "\n\n" + q2, "quotes": [q1, q2]}
    reply = _reply([
        _facet_slots(
            0,
            _slot("原料来源", "met", q1, kind="absence"),
            _slot("质检流程", "met", q2, kind="absence"),
        )
    ])
    _, report, _ = _run_shape(monkeypatch, shape, reply)
    line = [ln for ln in report.split(ABSENCE_HEADING, 1)[1].splitlines() if ln.strip().startswith("- ")][0]
    assert line.startswith(f"- {facet}：资料未提供（原料来源、质检流程）。")


def test_absence_line_caps_labels_at_two(monkeypatch, list_facets) -> None:
    facet = "原料来源、质检流程以及供应商数量"
    q1, q2, q3 = "资料没有说明原料来源。", "资料没有说明质检流程。", "资料没有说明供应商数量。"
    body = "\n\n".join([q1, q2, q3])
    shape = {"query": "三项分别是什么？", "facets": [facet], "body": body, "quotes": [q1, q2, q3]}
    reply = _reply([
        _facet_slots(
            0,
            _slot("原料来源", "met", q1, kind="absence"),
            _slot("质检流程", "met", q2, kind="absence"),
            _slot("供应商数量", "met", q3, kind="absence"),
        )
    ])
    researcher, report, _ = _run_shape(monkeypatch, shape, reply)
    line = [ln for ln in report.split(ABSENCE_HEADING, 1)[1].splitlines() if ln.strip().startswith("- ")][0]
    labels_part = line.split("：资料未提供", 1)[1].split("。原文：")[0]
    assert "（原料来源、质检流程）" in labels_part and "供应商数量" not in labels_part
    assert researcher.research_context.fact_counts["total"] == 3
    assert researcher.research_context.fact_counts["met"] == 3


def test_confirmation_line_names_confirmation_facts(monkeypatch, list_facets) -> None:
    facet = "是否允许押证件外借标本以及是否提供显微摄影预约"
    q1, q2 = "证据不足，无法判定押证件外借。", "显微摄影预约无法判定。"
    body = q1 + "\n\n" + q2
    shape = {"query": "押证件外借和显微摄影预约有没有？", "facets": [facet], "body": body, "quotes": [q1, q2]}
    reply = _reply([
        _facet_slots(
            0,
            _slot("押证件外借", "met", q1, kind="existence", confirmation_required=True, confirmation_quote=q1),
            _slot("显微摄影预约", "met", q2, kind="existence", confirmation_required=True, confirmation_quote=q2),
        )
    ])
    _, report, _ = _run_shape(monkeypatch, shape, reply)
    line = [ln for ln in report.split(CONFIRM_HEADING, 1)[1].splitlines() if ln.strip().startswith("- ")][0]
    assert "（押证件外借、显微摄影预约）" in line


def test_no_valid_facts_stays_honest(monkeypatch, list_facets) -> None:
    shape = {"query": "原料来源是什么？", "facets": ["原料来源"], "body": "报告没有这句话。", "quotes": []}
    reply = _reply([_facet_slots(0, _slot("原料来源", "met", "资料没有说明原料来源。"))])
    researcher, report, _ = _run_shape(monkeypatch, shape, reply)
    line = [ln for ln in _declaration_lines(report) if ln.strip()][0]
    assert line == "- 原料来源：未能确认报告是否回答"
    assert "（缺" not in line
    assert researcher.research_context.fact_counts["total"] == 0
    assert researcher.research_context.fact_counts["facets_without_facts"] == 1
    assert researcher.research_context.fact_coverage is None


def test_fact_labels_restore_facet_text(monkeypatch, list_facets) -> None:
    facet = "原料来源以及质检流程"
    body = "报告没有相关内容。"
    shape = {"query": "原料和质检分别是什么？", "facets": [facet], "body": body, "quotes": []}
    reply = _reply([
        _facet_slots(0, _slot("原料 来源", "unmet"), _slot("质检流程", "unmet"))
    ])
    _, report, _ = _run_shape(monkeypatch, shape, reply)
    line = [ln for ln in _declaration_lines(report) if ln.strip()][0]
    assert "（缺 原料来源、质检流程）" in line


def test_fact_counts_and_coverage() -> None:
    ctx = ResearchContext(core_query="q")
    ctx.set_facets([FacetStatus(facet_id=1, text="甲乙丙丁戊己")])
    ctx.record_facet_answers([{
        "status": "answered",
        "quote": "甲。",
        "raw": "甲。",
        "verified_by": "l1",
        "slots": [_slot("甲乙", "met", "甲。"), _slot("丙丁", "unmet"), _slot("戊己", "unknown")],
        "slots_valid": True,
    }])
    assert ctx.fact_counts is None            # 还没记“核对完成”
    ctx.record_answer_coverage_meta(source="llm", measured=True, seconds=1.0, error="")
    assert ctx.fact_counts == {"total": 3, "met": 1, "unmet": 1, "unknown": 1, "facets_without_facts": 0}
    assert abs(ctx.fact_coverage - 1 / 3) < 1e-9


def test_fact_counts_without_valid_slots() -> None:
    ctx = ResearchContext(core_query="q")
    ctx.set_facets([FacetStatus(facet_id=1, text="甲乙")])
    ctx.record_facet_answers([{
        "status": "unknown",
        "quote": "",
        "raw": "",
        "verified_by": "",
        "slots": [_slot("甲乙", "met", "不在报告里。")],
        "slots_valid": False,
    }])
    ctx.record_answer_coverage_meta(source="llm", measured=True, seconds=1.0, error="")
    assert ctx.fact_counts == {"total": 0, "met": 0, "unmet": 0, "unknown": 0, "facets_without_facts": 1}
    assert ctx.fact_coverage is None


# ---------------------------------------------------------------- plan/89：标签重复展示修复

DROP_LABELS = research_context_mod._drop_facet_duplicate_labels


def test_drop_facet_duplicate_labels_uses_normalized_text() -> None:
    assert DROP_LABELS("原料来源以及质检流程", ["原料来源以及质检流程", "质检流程", "原料 来源"]) == [
        "质检流程",
        "原料 来源",
    ]
    assert DROP_LABELS("原料来源", ["原料来源"]) == []


def test_absence_line_suppresses_duplicate_label(monkeypatch, list_facets) -> None:
    facet = "标本柜使用什么防潮剂"
    quote = "资料没有说明防潮剂。"
    shape = {"query": "标本柜使用什么防潮剂？", "facets": [facet], "body": quote, "quotes": [quote]}
    reply = _reply([_facet_slots(0, _slot(facet, "met", quote, kind="absence"))])
    _, report, _ = _run_shape(monkeypatch, shape, reply)
    line = [ln for ln in report.split(ABSENCE_HEADING, 1)[1].splitlines() if ln.strip().startswith("- ")][0]
    assert line == f"- {facet}：资料未提供。原文：{quote}"
    assert f"（{facet}）" not in line


def test_absence_line_keeps_only_nonduplicate_labels(monkeypatch, list_facets) -> None:
    facet = "原料来源以及质检流程"
    q1, q2 = "资料没有说明原料来源和质检流程。", "资料没有说明质检流程。"
    shape = {"query": "原料和质检分别是什么？", "facets": [facet], "body": q1 + "\n\n" + q2, "quotes": [q1, q2]}
    reply = _reply([
        _facet_slots(
            0,
            _slot(facet, "met", q1, kind="absence"),
            _slot("质检流程", "met", q2, kind="absence"),
        )
    ])
    _, report, _ = _run_shape(monkeypatch, shape, reply)
    line = [ln for ln in report.split(ABSENCE_HEADING, 1)[1].splitlines() if ln.strip().startswith("- ")][0]
    assert "（质检流程）" in line
    assert f"（{facet}）" not in line


def test_confirmation_line_suppresses_duplicate_label(monkeypatch, list_facets) -> None:
    facet = "是否披露防潮剂种类"
    quote = "资料尚未确认防潮剂种类，需要进一步核实。"
    shape = {"query": "是否披露防潮剂种类？", "facets": [facet], "body": quote, "quotes": [quote]}
    reply = _reply([
        _answered(0, facet, quote, kind="existence", confirmation_required=True, confirmation_quote=quote)
    ])
    _, report, _ = _run_shape(monkeypatch, shape, reply)
    line = [ln for ln in report.split(CONFIRM_HEADING, 1)[1].splitlines() if ln.strip().startswith("- ")][0]
    assert "公开资料尚未确认，需进一步核实" in line
    assert f"（{facet}）" not in line


def test_missing_marker_suppresses_duplicate_gap_label(monkeypatch, list_facets) -> None:
    facet = "原料来源"
    shape = {"query": "原料来源是什么？", "facets": [facet], "body": "报告没有相关内容。", "quotes": []}
    reply = _reply([_facet_slots(0, _slot(facet, "unmet"))])
    _, report, _ = _run_shape(monkeypatch, shape, reply)
    line = [ln for ln in _declaration_lines(report) if ln.strip()][0]
    assert line == f"- {facet}：报告未回答"


def test_partial_marker_keeps_gap_labels_unchanged(monkeypatch, list_facets) -> None:
    facet = "原料来源以及质检流程"
    quote = "原料来自东北。"
    shape = {"query": "原料和质检分别是什么？", "facets": [facet], "body": quote, "quotes": [quote]}
    reply = _reply([
        _facet_slots(0, _slot("原料来源", "met", quote), _slot("质检流程", "unmet"))
    ])
    _, report, _ = _run_shape(monkeypatch, shape, reply)
    line = [ln for ln in _declaration_lines(report) if ln.strip()][0]
    assert "部分回答，缺 质检流程" in line


# ---------------------------------------------------------------- plan/90：报告明说事项浮出

def _facet_with_absences(index: int, slots: list[dict], absences: list[dict]) -> dict:
    row = _facet_slots(index, *slots)
    row["report_absences"] = absences
    return row


def _run_coverage_with_absences(facet: str, body: str, row: dict):
    async def llm_call(prompt: str, purpose: str = "") -> str:
        if prompt.startswith(writer_mod._REPORT_ABSENCE_PROMPT):
            return _items_reply(row.get("report_absences") or [])
        assert prompt.startswith(writer_mod._ANSWER_COVERAGE_PROMPT)
        return _reply([row])
    return asyncio.run(writer_mod.check_answer_coverage_llm("问题", [facet], body, llm_call))


def test_valid_report_absence_is_declared(monkeypatch, list_facets) -> None:
    facet = "防潮服务有哪些内容和流程"
    q1, q2 = "防潮服务包括干燥柜管理。", "资料没有说明防潮剂种类。"
    shape = {"query": "防潮服务有哪些内容和流程？", "facets": [facet], "body": q1 + "\n\n" + q2, "quotes": [q1, q2]}
    reply = {
        "main": _reply([_facet_slots(0, _slot("防潮服务", "met", q1))]),
        "absence": _items_reply([{"item": "防潮剂种类", "quote": q2}]),
    }
    _, report, _ = _run_shape(monkeypatch, shape, reply)
    line = [ln for ln in report.split(ABSENCE_HEADING, 1)[1].splitlines() if ln.strip().startswith("- ")][0]
    assert line == f"- {facet}：资料未提供（防潮剂种类）。原文：{q2}"


def test_quote_not_in_report_drops_item() -> None:
    facet = "防潮服务有哪些内容和流程"
    body = "资料没有说明防潮剂种类。"
    row = _facet_with_absences(
        0, [_slot("防潮服务", "met", body)], [{"item": "防潮剂种类", "quote": "这句话不在报告里。"}]
    )
    statuses, meta = _run_coverage_with_absences(facet, body, row)
    assert statuses == ["answered"]
    assert meta["report_absences"] == [[]]
    assert "quote_not_in_report" in meta["report_absence_errors"][0]


def test_item_not_in_quote_drops_item() -> None:
    facet = "防潮服务有哪些内容和流程"
    body = "资料没有说明防潮剂种类。"
    row = _facet_with_absences(
        0, [_slot("防潮服务", "met", body)], [{"item": "湿度阈值", "quote": body}]
    )
    _, meta = _run_coverage_with_absences(facet, body, row)
    assert meta["report_absences"] == [[]]
    assert "item_not_in_quote" in meta["report_absence_errors"][0]


def test_quote_without_negative_marker_drops_item() -> None:
    facet = "防潮服务有哪些内容和流程"
    body = "防潮服务包括干燥柜管理。\n\n防潮剂种类包括在干燥柜管理中。"
    quote = "防潮剂种类包括在干燥柜管理中。"
    row = _facet_with_absences(
        0, [_slot("防潮服务", "met", body)], [{"item": "防潮剂种类", "quote": quote}]
    )
    _, meta = _run_coverage_with_absences(facet, body, row)
    assert meta["report_absences"] == [[]]
    assert "no_negative_marker" in meta["report_absence_errors"][0]


def test_report_absence_same_quote_merges_into_one_line(monkeypatch, list_facets) -> None:
    facet = "防潮服务有哪些内容和流程"
    q1 = "资料没有说明防潮剂种类。"
    shape = {"query": "防潮服务有哪些内容和流程？", "facets": [facet], "body": q1, "quotes": [q1]}
    reply = {
        "main": _reply([_facet_slots(0, _slot("防潮服务", "met", q1, kind="absence"))]),
        "absence": _items_reply([{"item": "防潮剂种类", "quote": q1}]),
    }
    _, report, _ = _run_shape(monkeypatch, shape, reply)
    lines = [ln for ln in report.split(ABSENCE_HEADING, 1)[1].splitlines() if ln.strip().startswith("- ")]
    assert len(lines) == 1
    assert "（防潮服务、防潮剂种类）" in lines[0]


def test_report_absences_same_quote_grouped(monkeypatch, list_facets) -> None:
    facet = "防潮服务有哪些内容和流程"
    q = "现有资料没有提供防潮剂种类、湿度阈值和更换周期。"
    body = "防潮服务包括干燥柜管理。\n\n" + q
    shape = {"query": "防潮服务有哪些内容和流程？", "facets": [facet], "body": body, "quotes": [body]}
    reply = {
        "main": _reply([_facet_slots(0, _slot("防潮服务", "met", "防潮服务包括干燥柜管理。"))]),
        "absence": _items_reply([
            {"item": "防潮剂种类", "quote": q},
            {"item": "湿度阈值", "quote": q},
            {"item": "更换周期", "quote": q},
        ]),
    }
    _, report, _ = _run_shape(monkeypatch, shape, reply)
    lines = [ln for ln in report.split(ABSENCE_HEADING, 1)[1].splitlines() if ln.strip().startswith("- ")]
    assert len(lines) == 1
    assert "（防潮剂种类、湿度阈值、更换周期）" in lines[0]


def test_missing_facet_does_not_print_report_absences(monkeypatch, list_facets) -> None:
    facet = "防潮服务有哪些内容和流程"
    q = "资料没有说明防潮剂种类。"
    shape = {"query": "防潮服务有哪些内容和流程？", "facets": [facet], "body": q, "quotes": [q]}
    reply = {
        "main": _reply([_facet_slots(0, _slot(facet, "unmet"))]),
        "absence": _items_reply([{"item": "防潮剂种类", "quote": q}]),
    }
    _, report, _ = _run_shape(monkeypatch, shape, reply)
    declaration = report.split("## 未覆盖/未完成方面", 1)[1]
    line = [ln for ln in declaration.splitlines() if ln.strip().startswith("- ")][0]
    assert line == f"- {facet}：报告未回答"
    assert "防潮剂种类" not in declaration


def test_report_absence_equal_to_facet_is_suppressed(monkeypatch, list_facets) -> None:
    facet = "防潮剂种类"
    q1, q2 = "防潮剂种类没有说明。", "资料没有说明防潮剂种类。"
    shape = {"query": "防潮剂种类是什么？", "facets": [facet], "body": q1 + "\n\n" + q2, "quotes": [q1, q2]}
    reply = {
        "main": _reply([_facet_slots(0, _slot(facet, "met", q1))]),
        "absence": _items_reply([{"item": facet, "quote": q2}]),
    }
    _, report, _ = _run_shape(monkeypatch, shape, reply)
    line = [ln for ln in report.split(ABSENCE_HEADING, 1)[1].splitlines() if ln.strip().startswith("- ")][0]
    assert line == f"- {facet}：资料未提供。原文：{q2}"


@pytest.mark.parametrize("name", list(SHAPES))
def test_report_absence_rule_is_shape_agnostic(monkeypatch, list_facets, name) -> None:
    shape = SHAPES[name]
    extra = "资料没有说明这一事项。"
    body = shape["body"] + "\n\n" + extra
    reply = {
        "main": _reply([
            _facet_slots(0, _slot(shape["facets"][0], "met", shape["quotes"][0])),
            _answered(1, shape["facets"][1], shape["quotes"][1]),
            _missing(2, shape["facets"][2]),
        ]),
        "absence": _items_reply([{"item": "这一事项", "quote": extra}], [], []),
    }
    researcher, report, _ = _run_shape(monkeypatch, shape, reply, body=body)
    line = [ln for ln in report.split(ABSENCE_HEADING, 1)[1].splitlines() if ln.strip().startswith("- ")][0]
    assert f"- {shape['facets'][0]}：资料未提供（这一事项）。原文：{extra}" in line
    assert report.startswith(body.rstrip() + "\n\n")
    assert researcher.research_context.fact_coverage == pytest.approx(2 / 3)


def test_absence_extractor_timeout_keeps_main_result() -> None:
    async def llm_call(prompt: str, purpose: str = "") -> str:
        if prompt.startswith(writer_mod._REPORT_ABSENCE_PROMPT):
            raise asyncio.TimeoutError()
        return _reply([_facet_slots(0, _slot("原料来源", "met", "已披露原料来源。"))])

    statuses, meta = asyncio.run(
        writer_mod.check_answer_coverage_llm("问题", ["原料来源"], "已披露原料来源。", llm_call)
    )
    assert statuses == ["answered"]
    assert meta["report_absences"] == [[]]
    assert meta["report_absence_source"] == "fallback"
    assert meta["report_absence_error"] == "TimeoutError"


def test_absence_extractor_invalid_json_keeps_main_result() -> None:
    async def llm_call(prompt: str, purpose: str = "") -> str:
        if prompt.startswith(writer_mod._REPORT_ABSENCE_PROMPT):
            return "不是 JSON"
        return _reply([_facet_slots(0, _slot("原料来源", "met", "已披露原料来源。"))])

    statuses, meta = asyncio.run(
        writer_mod.check_answer_coverage_llm("问题", ["原料来源"], "已披露原料来源。", llm_call)
    )
    assert statuses == ["answered"]
    assert meta["report_absences"] == [[]]
    assert meta["report_absence_source"] == "fallback"
    assert meta["report_absence_error"] == "parse_failed"


# ---------------------------------------------------------------- plan/91：声明合并与限条

def _absence_facet(
    index: int,
    text: str,
    slots: list[dict] | None = None,
    report_absences: list[dict] | None = None,
) -> FacetStatus:
    return FacetStatus(
        facet_id=index,
        text=text,
        answer_status="answered",
        slots=list(slots or []),
        report_absences=list(report_absences or []),
    )


def _absence_lines(facets: list[FacetStatus]) -> list[str]:
    ctx = ResearchContext(core_query="问题")
    ctx.set_facets(facets)
    return ctx._absence_lines()


def test_absence_lines_merge_same_facet_into_one_line() -> None:
    q1, q2, q3 = "资料没有说明原料来源。", "资料没有说明质检流程。", "资料没有说明供应商数量。"
    facet = _absence_facet(
        1,
        "原料来源、质检流程以及供应商数量",
        slots=[
            _slot("原料来源", "met", q1, kind="absence"),
            _slot("质检流程", "met", q2, kind="absence"),
        ],
        report_absences=[
            {"item": "供应商数量", "quote": q2},
            {"item": "额外事项", "quote": q3},
            {"item": "另一事项", "quote": q3},
        ],
    )
    lines = _absence_lines([facet])
    assert len(lines) == 1
    line = lines[0]
    assert line.startswith("- 原料来源、质检流程以及供应商数量：资料未提供")
    for label in ("原料来源", "质检流程", "供应商数量", "额外事项", "另一事项"):
        assert label in line
    assert "等共 3 句" in line
    assert q1.rstrip("。") in line and q2.rstrip("。") in line


def test_absence_lines_cap_labels_at_six_and_count_rest() -> None:
    q = "资料没有说明这些事项。"
    items = [{"item": f"事项{i}", "quote": q} for i in range(1, 9)]
    facet = _absence_facet(1, "这些事项分别是什么", report_absences=items)
    lines = _absence_lines([facet])
    assert len(lines) == 1
    line = lines[0]
    assert "事项1、事项2、事项3、事项4、事项5、事项6 等共 8 项" in line
    assert "事项7" not in line and "事项8" not in line


def test_absence_lines_cap_quotes_at_two_and_count_rest() -> None:
    q1, q2, q3 = "资料没有事项一。", "资料没有事项二。", "资料没有事项三。"
    facet = _absence_facet(
        1,
        "各项情况是什么",
        report_absences=[
            {"item": "事项一", "quote": q1},
            {"item": "事项二", "quote": q2},
            {"item": "事项三", "quote": q3},
        ],
    )
    line = _absence_lines([facet])[0]
    assert q1.rstrip("。") in line and q2.rstrip("。") in line
    assert q3.rstrip("。") not in line
    assert "等共 3 句" in line


def test_absence_lines_cap_lines_at_ten_and_count_rest() -> None:
    facets = [
        _absence_facet(
            i,
            f"方面{i}",
            slots=[_slot(f"事项{i}", "met", f"资料没有事项{i}。", kind="absence")],
        )
        for i in range(1, 13)
    ]
    lines = _absence_lines(facets)
    assert len(lines) == 11
    assert lines[-1] == "- 另有 2 个方面资料未提供（未展开）"
    assert all(f"方面{i}" in lines[i - 1] for i in range(1, 11))
    assert "方面11" not in "\n".join(lines) and "方面12" not in "\n".join(lines)


def test_absence_lines_dedupe_labels_and_quotes() -> None:
    q = "资料没有说明防潮剂。"
    facet = _absence_facet(
        1,
        "防潮服务有哪些内容",
        slots=[_slot("防潮剂", "met", q, kind="absence")],
        report_absences=[
            {"item": "防潮剂", "quote": q},
            {"item": "防潮 剂", "quote": q + " "},
        ],
    )
    line = _absence_lines([facet])[0]
    labels_part = line.split("。原文：", 1)[0]
    assert labels_part.count("防潮剂") == 1
    assert "原文：" + q.rstrip("。") in line
    assert "等共" not in line
