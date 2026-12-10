"""plan/70 修法一：声明门与"只印数量"的异形夹具单测。

四组异形查询（无年份 / 无指标 / 开放式 / 多实体对比）× plan/70 §2.1.1 六种情形：
全部放行、部分放行、剪括号、括号不闭合或剪完为空、门失败（异常/解析失败/条数不符）、
开关关闭。每种情形都断言：报告正文逐字节不变；印出的每一行都是"剪过的方面文字＋
固定措辞"；判"超出"的方面在声明里一个字都不出现（AGENTS §0.5.7）。

另测回滚形态：只印数量——不调模型、只印一行数量、账本记未判定/没印。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

import gpt_researcher.context.research_context as research_context_mod
from gpt_researcher.context.model import FacetStatus
from gpt_researcher.context.research_context import DECLARATION_HEADING, ResearchContext
from gpt_researcher.stages import writer as writer_mod
from gpt_researcher.stages.writer import ReportGenerator

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "outputs" / "memory_eval_v4" / "scripts"))
import p134_a_compute_plan67 as scorer  # noqa: E402

HEADING = f"## {DECLARATION_HEADING}"
COUNT_LINE = (
    "- 有 {n} 个方面未能覆盖或未能确认是否已回答"
    "（为避免列出您没有问到的内容，此处不逐条列出）"
)
BODY = "报告正文第一段，讲的是总体情况。\n\n报告正文第二段，给出一些补充说明。"

# 四组异形：查询与方面（方面里带括号举例，模拟"资料里的具体事物"混进方面）
SHAPES = {
    "无年份": {
        "query": "这家营养补充剂厂商的核心原料来源是什么？质检流程如何？",
        "facets": [
            "核心原料来自哪些地区（如东北平原）",
            "原料供应商共有几家",
            "质检流程包括哪些环节（如抽检比例）",
        ],
    },
    "无指标": {
        "query": "公司创始人的从业背景是什么？研发团队的规模有多大？",
        "facets": [
            "创始人在哪些公司工作过（含早期创业公司）",
            "创始人的专业背景是什么",
            "研发团队分布在哪些城市",
        ],
    },
    "开放式": {
        "query": "综合来看，这个开源项目的长期价值体现在哪些方面？",
        "facets": [
            "项目的长期价值（如生态兼容）体现在哪些方面",
            "社区的活跃度（每周新增贡献者）如何",
            "项目的主要风险有哪些",
        ],
    },
    "多实体对比": {
        "query": "方案 A 和方案 B 在部署成本、维护难度上有什么差异？",
        "facets": [
            "方案 A 和方案 B 的部署成本（含硬件投入）差异",
            "方案 A 和方案 B 的维护难度差异",
            "两个方案各自适合什么团队",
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
    working_memory_answer_coverage = False
    working_memory_declaration_gate = True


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


def _make_researcher(shape: dict, **flags) -> _FakeResearcher:
    researcher = _FakeResearcher()
    researcher.query = shape["query"]
    researcher.cfg = _FakeCfg()
    for key, value in flags.items():
        setattr(researcher.cfg, key, value)
    researcher.research_context = ResearchContext(core_query=shape["query"])
    researcher.research_context.set_facets(
        [
            FacetStatus(facet_id=i + 1, text=text, covered_by=[1], status="covered",
                        answer_status="missing")
            for i, text in enumerate(shape["facets"])
        ]
    )
    return researcher


def _gate_reply(verdicts: list[bool]) -> str:
    return json.dumps(
        {"items": [{"item_index": i, "asked_by_user": v} for i, v in enumerate(verdicts)]},
        ensure_ascii=False,
    )


def _write(monkeypatch, researcher, gate_reply, body: str = BODY) -> tuple[str, list[dict]]:
    """走完整的 ReportGenerator.write_report；返回 (最终报告, 声明门调用参数列表)。"""
    gate_calls: list[dict] = []

    async def _fake_generate(**kwargs):
        return body

    async def _fake_llm(**kwargs):
        prompt = kwargs["messages"][0]["content"]
        if prompt.startswith(writer_mod._DECLARATION_GATE_PROMPT):
            gate_calls.append(kwargs)
            if isinstance(gate_reply, Exception):
                raise gate_reply
            return gate_reply
        return "不该走到答案核对调用"

    monkeypatch.setattr(writer_mod, "generate_report", _fake_generate)
    monkeypatch.setattr(writer_mod, "create_chat_completion", _fake_llm)

    async def _run() -> str:
        return await ReportGenerator(researcher).write_report()

    return asyncio.run(_run()), gate_calls


def _declaration_lines(report: str) -> list[str]:
    assert HEADING in report, "应有声明小节"
    return [ln for ln in report.split(HEADING, 1)[1].splitlines() if ln.strip()]


def _assert_body_untouched(report: str, body: str = BODY) -> None:
    assert report.split(HEADING, 1)[0] == body.rstrip() + "\n\n"


@pytest.fixture
def list_facets(monkeypatch):
    """机制全开的打印形态：常量 True（声明门开关由各用例单独给）。"""
    monkeypatch.setattr(research_context_mod, "_DECLARATION_LIST_FACETS", True)


# ---------------------------------------------------------------- 六种情形 × 四组异形


def test_all_verdicts_asked_prints_all_in_order(monkeypatch, list_facets) -> None:
    for name, shape in SHAPES.items():
        researcher = _make_researcher(shape)
        report, calls = _write(monkeypatch, researcher, _gate_reply([True, True, True]))
        assert len(calls) == 1, name
        # 声明门与答案核对共用同一个输出上限常量（v6/v7：65536，防思考吃光正文）
        assert calls[0]["max_tokens"] == writer_mod._ANSWER_COVERAGE_MAX_TOKENS == 65536, name
        _assert_body_untouched(report)
        lines = _declaration_lines(report)
        expected = [
            f"- {writer_mod._strip_declaration_brackets(text)}：报告未回答"
            for text in shape["facets"]
        ]
        assert lines == expected, name
        state = researcher.research_context.state
        assert [f.declaration_in_query for f in state.facets] == [True, True, True], name
        assert state.declaration_gate_source == "llm" and state.declaration_gate_error == "", name


def test_default_gate_keeps_partial_unknown_and_missing(monkeypatch) -> None:
    shape = {
        "query": "请说明收入、利润、交付安排和续约情况。",
        "facets": ["收入、利润和现金流情况", "交付时间安排", "客户续约情况"],
    }
    researcher = _make_researcher(shape)
    ctx = researcher.research_context
    ctx.record_facet_answers(
        [
            {
                "status": "answered",
                "quote": "报告只给出了收入情况。",
                "unmet_slots": ["利润和现金流情况"],
            },
            {"status": "unknown", "quote": "", "unmet_slots": []},
            {"status": "missing", "quote": "", "unmet_slots": []},
        ]
    )
    ctx.record_answer_coverage_meta(source="llm", measured=True, seconds=1.0, error="")

    report, calls = _write(monkeypatch, researcher, _gate_reply([True, True, True]))

    assert research_context_mod._DECLARATION_LIST_FACETS is True
    assert len(calls) == 1
    assert _declaration_lines(report) == [
        "- 收入、利润和现金流情况：部分回答，缺 利润和现金流情况",
        "- 交付时间安排：未能确认报告是否回答",
        "- 客户续约情况：报告未回答",
    ]


def test_partial_verdicts_prints_only_asked_in_order(monkeypatch, list_facets) -> None:
    for name, shape in SHAPES.items():
        researcher = _make_researcher(shape)
        report, _ = _write(monkeypatch, researcher, _gate_reply([False, True, True]))
        _assert_body_untouched(report)
        lines = _declaration_lines(report)
        assert lines == [
            f"- {writer_mod._strip_declaration_brackets(text)}：报告未回答"
            for text in shape["facets"][1:]
        ], name
        # 判"超出"的方面：一个字都不出现（原句、括号内容、剪过的文字都不行）
        beyond_pruned = writer_mod._strip_declaration_brackets(shape["facets"][0])
        assert beyond_pruned not in report, name
        assert "（" not in report and "(" not in report, name
        state = researcher.research_context.state
        assert [f.declaration_in_query for f in state.facets] == [False, True, True], name
        assert state.facets[0].declaration_text == "", name


def test_brackets_are_pruned_chinese_english_nested_multiple(monkeypatch, list_facets) -> None:
    shapes = {
        "中文": ("甲（乙）丙", "甲丙"),
        "英文": ("甲 (乙) 丙", "甲 丙"),
        "多层": ("甲（乙（丙）丁）戊", "甲戊"),
        "多个": ("甲（乙）丙（丁）戊", "甲丙戊"),
    }
    for name, (raw, expected) in shapes.items():
        shape = {"query": "用户问题是什么？", "facets": [raw, "第二个方面", "第三个方面"]}
        researcher = _make_researcher(shape)
        report, _ = _write(monkeypatch, researcher, _gate_reply([True, True, True]))
        lines = _declaration_lines(report)
        assert lines[0] == f"- {expected}：报告未回答", name
        assert raw not in report, name                     # 带括号的原文不出现
        assert researcher.research_context.state.facets[0].declaration_text == expected, name


def test_unclosed_or_empty_bracket_not_printed_and_reason_kept(monkeypatch, list_facets) -> None:
    shape = {
        "query": "用户问题是什么？",
        "facets": ["括号没闭合（乙", "（整条都在括号里）", "第三个方面"],
    }
    researcher = _make_researcher(shape)
    report, calls = _write(monkeypatch, researcher, _gate_reply([True]))
    # 只有一条可剪的条目进入确认调用；另外两条不送、也不印
    assert len(calls) == 1
    prompt = calls[0]["messages"][0]["content"]
    assert prompt.endswith("0. 第三个方面")
    assert "括号没闭合" not in prompt and "整条都在括号里" not in prompt
    lines = _declaration_lines(report)
    assert lines == ["- 第三个方面：报告未回答"]
    facets = researcher.research_context.state.facets
    assert facets[0].declaration_in_query is None and facets[0].declaration_text == ""
    assert facets[1].declaration_in_query is None and facets[1].declaration_text == ""


def test_gate_failures_print_only_count_line(monkeypatch, list_facets) -> None:
    cases = {
        "不是 JSON": "parse_failed",
        json.dumps({"items": [{"item_index": 0, "asked_by_user": True}]}): "count_mismatch",
        json.dumps({"items": [{"item_index": 0, "asked_by_user": True},
                              {"item_index": 0, "asked_by_user": True},
                              {"item_index": 2, "asked_by_user": True}]}): "index_mismatch",
        "": "empty_response",
    }
    for name, shape in SHAPES.items():
        for reply, error in cases.items():
            researcher = _make_researcher(shape)
            report, _ = _write(monkeypatch, researcher, reply)
            _assert_body_untouched(report)
            assert _declaration_lines(report) == [COUNT_LINE.format(n=3)], (name, error)
            assert all(text not in report for text in shape["facets"]), (name, error)
            state = researcher.research_context.state
            assert (state.declaration_gate_source, state.declaration_gate_error) == ("fallback", error), (name, error)
            assert all(f.declaration_text == "" for f in state.facets), (name, error)

    # 调用异常（含超时）走同一条兜底
    for name, shape in SHAPES.items():
        researcher = _make_researcher(shape)
        report, _ = _write(monkeypatch, researcher, RuntimeError("连接断了"))
        assert _declaration_lines(report) == [COUNT_LINE.format(n=3)], name
        assert researcher.research_context.state.declaration_gate_error == "RuntimeError", name


def test_gate_timeout_constant_and_fallback(monkeypatch, list_facets) -> None:
    captured: dict = {}

    async def _timeout(coro, timeout=None):
        captured["timeout"] = timeout
        coro.close()
        raise asyncio.TimeoutError()

    shape = SHAPES["无年份"]
    researcher = _make_researcher(shape)
    monkeypatch.setattr(asyncio, "wait_for", _timeout)
    report, _ = _write(monkeypatch, researcher, "不该被调用")
    assert captured["timeout"] == writer_mod._DECLARATION_GATE_TIMEOUT_S == 300
    assert _declaration_lines(report) == [COUNT_LINE.format(n=3)]
    state = researcher.research_context.state
    assert (state.declaration_gate_source, state.declaration_gate_error) == ("fallback", "TimeoutError")


def test_gate_switch_off_keeps_listing_with_pruned_text(monkeypatch, list_facets) -> None:
    for name, shape in SHAPES.items():
        researcher = _make_researcher(shape, working_memory_declaration_gate=False)
        report, calls = _write(monkeypatch, researcher, "不该被调用")
        assert calls == [], name                                   # 开关关闭不调模型
        _assert_body_untouched(report)
        lines = _declaration_lines(report)
        # plan/71 第 5 步起：逐条列出，但用剪过括号的文字；判"超出"的概念不参与（门关）
        pruned = [writer_mod._strip_declaration_brackets(text) for text in shape["facets"]]
        assert lines == [f"- {text}：报告未回答" for text in pruned], name
        state = researcher.research_context.state
        assert (state.declaration_gate_source, state.declaration_gate_seconds,
                state.declaration_gate_error) == ("off", 0.0, "")
        assert [f.declaration_text for f in state.facets] == pruned, name
        assert all(f.declaration_in_query is None for f in state.facets), name


def test_default_listing_uses_pruned_text_and_ledger(monkeypatch) -> None:
    """plan/71 默认形态：逐条列出、剪过括号、报告正文不变、账本记实际印出的文字。"""
    raw = "甲（乙）丙"
    shape = {"query": "用户问题是什么？", "facets": [raw, "第二个方面", "第三个方面"]}
    researcher = _make_researcher(shape, working_memory_declaration_gate=False)
    report, calls = _write(monkeypatch, researcher, "不该被调用")
    assert calls == []
    _assert_body_untouched(report)
    assert _declaration_lines(report)[0] == "- 甲丙：报告未回答"
    assert raw not in report
    state = researcher.research_context.state
    assert state.facets[0].declaration_text == "甲丙"
    assert state.facets[0].declaration_in_query is None


# ---------------------------------------------------------------- 回滚形态：只印数量


def test_count_only_mode_never_calls_model(monkeypatch) -> None:
    """回滚形态（常量 False 排在最前）：声明门开关开或关都不调模型，只印一行数量。"""
    monkeypatch.setattr(research_context_mod, "_DECLARATION_LIST_FACETS", False)
    for gate in (True, False):
        for name, shape in SHAPES.items():
            researcher = _make_researcher(shape, working_memory_declaration_gate=gate)
            report, calls = _write(monkeypatch, researcher, "不该被调用")
            assert calls == [], (gate, name)
            _assert_body_untouched(report)
            assert _declaration_lines(report) == [COUNT_LINE.format(n=3)], (gate, name)
            assert all(text not in report for text in shape["facets"]), (gate, name)
            state = researcher.research_context.state
            assert (state.declaration_gate_source, state.declaration_gate_seconds,
                    state.declaration_gate_error) == ("off", 0.0, ""), (gate, name)
            for facet in state.facets:
                assert facet.declaration_in_query is None
                assert facet.declaration_text == ""


def test_default_has_no_section_when_nothing_to_declare(monkeypatch) -> None:
    shape = {"query": "用户问题是什么？", "facets": ["一个方面"]}
    researcher = _make_researcher(shape)
    for facet in researcher.research_context.state.facets:
        facet.answer_status = "answered"
    report, calls = _write(monkeypatch, researcher, "不该被调用")
    assert calls == [] and HEADING not in report


# ---------------------------------------------------------------- 确认函数（模块级）

def test_confirm_prompt_and_parse_roundtrip() -> None:
    captured: dict = {}

    async def llm_call(prompt: str) -> str:
        captured["prompt"] = prompt
        return _gate_reply([True, False])

    verdicts, meta = asyncio.run(
        writer_mod.confirm_declaration_items("原始问题甲", ["第一条", "第二条"], llm_call)
    )
    assert verdicts == [True, False]
    assert meta["source"] == "llm" and meta["error"] == ""
    assert captured["prompt"] == (
        writer_mod._DECLARATION_GATE_PROMPT
        + "\n\n原始问题：原始问题甲\n条目清单（编号从 0 开始）：\n0. 第一条\n1. 第二条"
    )
    assert "示例" not in writer_mod._DECLARATION_GATE_PROMPT


def test_confirm_empty_items_skips_call() -> None:
    async def llm_call(prompt: str) -> str:  # pragma: no cover - 不应被调用
        raise AssertionError("没有条目时不得调模型")

    verdicts, meta = asyncio.run(writer_mod.confirm_declaration_items("q", [], llm_call))
    assert verdicts == [] and meta["source"] == "skipped"


def test_confirm_failures_return_none() -> None:
    async def bad_json(prompt: str) -> str:
        return "不是 JSON"

    async def wrong_count(prompt: str) -> str:
        return _gate_reply([True])

    async def boom(prompt: str) -> str:
        raise RuntimeError("连接断了")

    for fn, error in ((bad_json, "parse_failed"), (wrong_count, "count_mismatch"),
                      (boom, "RuntimeError")):
        verdicts, meta = asyncio.run(writer_mod.confirm_declaration_items("q", ["甲", "乙"], fn))
        assert verdicts is None, error
        assert (meta["source"], meta["error"]) == ("fallback", error)


# ---------------------------------------------------------------- 剪括号行为与判分器一致


def test_strip_brackets_matches_scorer():
    cases = [
        "竞争格局变化为沁原医疗器械带来哪些机会？",
        "智能水表更换工程（如远传抄表）进展如何",
        "甲公司 (含子公司) 的收入",
        "甲（乙（丙）丁）戊",
        "甲（乙）丙（丁）戊",
        "括号没闭合（乙",
        "多余右括号）乙",
        "（整条在括号里）",
        "",
        "  前后  空白  ",
    ]
    for text in cases:
        assert writer_mod._strip_declaration_brackets(text) == scorer.strip_bracketed(text), text
