# -*- coding: utf-8 -*-
"""plan/70 §2.3(2)：判分器声明门读数的人工夹具自测（不依赖真实考卷、不调模型）。

只加键不改旧键：每组夹具同时断言新读数与旧读数（plan/69 口径）不受彼此影响。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "outputs" / "评测资产" / "长期情景记忆" / "v4" / "scripts"))
import p134_a_compute_plan67 as scorer  # noqa: E402

DECL = "## 未覆盖/未完成方面"


def make_task(query: str = "甲公司的储备情况如何") -> dict:
    return {
        "task_id": "FX70",
        "target": "甲公司",
        "query": query,
        "canary": "FX70-CANARY",
        "facts": [
            {"id": "F1", "doc": "FX70-E1", "aliases": ["800 兆瓦"],
             "patterns": [["2024", "储备"]], "subject": ["800", "兆瓦"]},
        ],
        "distractor_facts": [{"id": "D1", "entity": "乙公司", "aliases": ["开放通风"]}],
    }


def make_meta(facets: list[dict] | None = None, source: str = "llm", measured: bool = True,
              gate_source: str | None = None) -> dict:
    meta = {
        "scenario": "smoke",
        "plan": ["2024 储备"],
        "records": [{"sub_query": "q", "role": "planned", "markers": ["FX70-E1"]}],
        "supplements": [],
    }
    if facets is not None:
        state = {
            "facets": facets,
            "answer_coverage_source": source,
            "answer_coverage_measured": measured,
        }
        if gate_source is not None:
            state["declaration_gate_source"] = gate_source
            state["declaration_gate_seconds"] = 12.5
            state["declaration_gate_error"] = ""
        meta["task_state"] = state
    return meta


def facet(index: int, text: str, status: str, **extra) -> dict:
    out = {"facet_id": index + 1, "text": text, "answer_status": status}
    out.update(extra)
    return out


ROWS = [{"stage": "subquery", "sub_query": "q", "returned_doc_ids": ["FX70-E1"], "role": "planned"}]

ANSWERED = "甲公司 2024 年储备为 800 兆瓦。"
UNANSWERED = "甲公司概况如下。"
F0 = "2024 年储备规模是多少"          # 对得上事实 F1
F1_TEXT = "创始人的籍贯是哪里"        # 对不上任何事实
F2_TEXT = "未来三年的扩张计划（如新建厂房、海外并购）是什么"  # 对不上事实，带括号举例


def run(report: str, facets=None, ratings=None, adjudications=None,
        asked_ratings=None, asked_adj=None, task=None, meta=None,
        measured: bool | None = None, gate_source: str | None = None):
    if measured is not None or gate_source is not None:
        meta = make_meta(facets, measured=measured if measured is not None else True,
                         gate_source=gate_source)
    return scorer.eval_run(
        task or make_task(),
        meta if meta is not None else make_meta(facets),
        ROWS,
        report,
        {},
        ratings or {},
        adjudications or {},
        asked_ratings or {},
        asked_adj or {},
    )


# ---------------------------------------------------------------- 剪括号


def test_strip_bracketed_chinese_and_english():
    assert scorer.strip_bracketed("机会（如海外并购）有哪些") == "机会有哪些"
    assert scorer.strip_bracketed("机会 (如海外并购) 有哪些") == "机会 有哪些"


def test_strip_bracketed_nested_and_multiple():
    assert scorer.strip_bracketed("外部（含（ nested）内层）风险") == "外部风险"
    # 括号前后没有空白时不补空格；有空白才收成一个空格
    assert scorer.strip_bracketed("a（一）b（二）c") == "abc"


def test_strip_bracketed_unclosed_and_extra_close():
    assert scorer.strip_bracketed("没有闭合（的例子") is None
    assert scorer.strip_bracketed("多余的右括号）在这里") is None


def test_strip_bracketed_empty_and_plain():
    assert scorer.strip_bracketed("（整条都在括号里）") == ""
    assert scorer.strip_bracketed("没有括号的一句话") == "没有括号的一句话"
    assert scorer.strip_bracketed("") == ""


# ---------------------------------------------------------------- 越界声明行（B2 口径）


def test_d01_printed_beyond_counts_as_oob():
    """印出的声明行、真值"超出" → 越界声明行 1。"""
    facets = [
        facet(0, F1_TEXT, "missing",
              declaration_in_query=False, declaration_text=F1_TEXT),
    ]
    report = UNANSWERED + f"\n\n{DECL}\n- {F1_TEXT}：报告未回答\n"
    res = run(report, facets, asked_ratings={0: [False, False]})
    cov = res["answer_coverage"]
    assert cov["oob_declared_lines"] == 1
    assert cov["asked_truth_beyond"] == 1
    assert cov["rows"][0]["printed"] is True
    # 旧字段不受影响
    assert cov["declared"] == 1


def test_d02_gate_suppressed_beyond_is_not_oob_and_not_silent_miss():
    """门判"超出"没印：不算越界行；真值没答也不算悄悄漏答（B3 过滤）。"""
    facets = [
        facet(0, F1_TEXT, "missing",
              declaration_in_query=False, declaration_text=""),
    ]
    report = UNANSWERED + f"\n\n{DECL}\n- 答案覆盖检查未完成（超时或解析失败），报告是否回答了其余方面未经逐项核对\n"
    res = run(report, facets, asked_ratings={0: [False, False]})
    cov = res["answer_coverage"]
    assert cov["oob_declared_lines"] == 0
    assert cov["silent_miss"] == 0  # 旧口径：answer_status != answered
    assert cov["silent_miss_asked"] == 0


def test_d03_missed_asked_undeclared_is_silent_miss_asked():
    """真值没答、用户问到的、没印出来 → 悄悄漏答（按一维过滤的口径）计入。"""
    facets = [facet(0, F1_TEXT, "answered")]
    res = run(UNANSWERED, facets, ratings={0: [False, False]}, asked_ratings={0: [True, True]})
    cov = res["answer_coverage"]
    assert cov["silent_miss"] == 1
    assert cov["silent_miss_asked"] == 1
    assert cov["truth_missed_asked"] == 1


def test_d04_missed_beyond_not_counted_as_silent_miss_asked():
    """真值没答但"超出"：新口径不算悄悄漏答（旧字段 silent_miss 不变）。"""
    facets = [facet(0, F1_TEXT, "answered")]
    res = run(UNANSWERED, facets, ratings={0: [False, False]}, asked_ratings={0: [False, False]})
    cov = res["answer_coverage"]
    assert cov["silent_miss"] == 1
    assert cov["silent_miss_asked"] == 0
    assert cov["truth_missed_asked"] == 0


def test_d05_undetermined_asked_still_counts_as_silent_miss_asked():
    """没票（未判）的方面：过滤不生效，等同"用户问到的"处理（旧数据退化口径）。"""
    facets = [facet(0, F1_TEXT, "answered")]
    res = run(UNANSWERED, facets, ratings={0: [False, False]})
    cov = res["answer_coverage"]
    assert cov["asked_truth_disputed"] == 1
    assert cov["silent_miss_asked"] == 1


def test_d06_disputed_asked_votes_still_count():
    """两位评估员投票不一致：asked_truth 争议，过滤不生效。"""
    facets = [facet(0, F1_TEXT, "answered")]
    res = run(UNANSWERED, facets, ratings={0: [False, False]}, asked_ratings={0: [True, False]})
    cov = res["answer_coverage"]
    assert cov["asked_truth_disputed"] == 1
    assert cov["silent_miss_asked"] == 1


def test_d07_asked_adjudication_overrides_votes():
    """裁决优先：判 beyond 后过滤生效。"""
    facets = [facet(0, F1_TEXT, "answered")]
    res = run(UNANSWERED, facets, ratings={0: [False, False]},
              asked_ratings={0: [True, True]}, asked_adj={0: "beyond"})
    cov = res["answer_coverage"]
    assert cov["asked_truth_beyond"] == 1
    assert cov["silent_miss_asked"] == 0


def test_d08_old_data_without_new_fields_degrades_to_old_semantics():
    """旧数据（无 declaration_text/declaration_in_query、无 asked 票）：新键与旧键同值。"""
    facets = [facet(0, F0, "answered"), facet(1, F1_TEXT, "missing")]
    report = UNANSWERED + f"\n\n{DECL}\n- {F1_TEXT}：报告未回答\n"
    res = run(report, facets, ratings={0: [True, True], 1: [False, False]})
    cov = res["answer_coverage"]
    assert cov["silent_miss"] == 0
    assert cov["silent_miss_asked"] == 0
    assert cov["oob_declared_lines"] == 0
    assert cov["rows"][1]["printed"] is True          # 按声明小节文本判断
    assert cov["rows"][1]["declaration_in_query"] is None


def test_d09_printed_from_declaration_text_field_beats_section_matching():
    """账本 declaration_text 为空（兜底只印数量）→ 没印，即便小节里还有方面原文也不算。"""
    facets = [facet(0, F1_TEXT, "missing", declaration_in_query=None, declaration_text="")]
    report = UNANSWERED + f"\n\n{DECL}\n- 有 1 个方面未能覆盖或未能确认是否已回答（为避免列出您没有问到的内容，此处不逐条列出）\n"
    res = run(report, facets, asked_ratings={0: [False, False]})
    cov = res["answer_coverage"]
    assert cov["rows"][0]["printed"] is False
    assert cov["rows"][0]["printed_kind"] is None
    assert cov["oob_declared_lines"] == 0


# ---------------------------------------------------------------- 声明行类别（B4/B5 口径）


def test_d10_printed_missing_line_kind_and_truth():
    facets = [
        facet(0, F0, "missing"),
        facet(1, F1_TEXT, "missing"),
    ]
    report = UNANSWERED + f"\n\n{DECL}\n- {F0}：报告未回答\n- {F1_TEXT}：报告未回答\n"
    res = run(report, facets, ratings={0: [False, False], 1: [False, False]})
    cov = res["answer_coverage"]
    assert cov["printed_missing_lines"] == 2
    assert cov["printed_missing_true"] == 2  # 两个真值都是 missed（F0 对得上事实但 S4 未命中）


def test_d11_printed_unknown_line_kind():
    facets = [facet(0, F1_TEXT, "unknown")]
    report = UNANSWERED + f"\n\n{DECL}\n- {F1_TEXT}：未能确认报告是否回答\n"
    res = run(report, facets, measured=True)
    cov = res["answer_coverage"]
    assert cov["printed_unknown_lines"] == 1
    assert cov["printed_missing_lines"] == 0


def test_d12_printed_missing_beyond_is_not_accurate():
    """越界的"报告未回答"行按误声明计：不进 printed_missing_true。"""
    facets = [facet(0, F1_TEXT, "missing")]
    report = UNANSWERED + f"\n\n{DECL}\n- {F1_TEXT}：报告未回答\n"
    res = run(report, facets, ratings={0: [False, False]}, asked_ratings={0: [False, False]})
    cov = res["answer_coverage"]
    assert cov["printed_missing_lines"] == 1
    assert cov["printed_missing_true"] == 0


# ---------------------------------------------------------------- 声明门状态透传


def test_d13_gate_state_passthrough_and_fallback_count():
    facets = [facet(0, F1_TEXT, "unknown")]
    res = run(UNANSWERED, facets, gate_source="fallback")
    assert res["declaration_gate_source"] == "fallback"
    assert res["declaration_gate_seconds"] == 12.5
    assert res["answer_coverage"]["gate_source"] == "fallback"


def test_d14_gate_state_absent_on_old_data():
    facets = [facet(0, F1_TEXT, "unknown")]
    res = run(UNANSWERED, facets)
    assert res["declaration_gate_source"] is None
    assert res["answer_coverage"]["gate_source"] is None


# ---------------------------------------------------------------- 旧键回归（新参数传入时旧键逐项不变）


def test_d15_old_keys_unchanged_when_asked_ratings_given():
    facets = [facet(0, F0, "answered"), facet(1, F1_TEXT, "missing")]
    report = UNANSWERED + f"\n\n{DECL}\n- {F1_TEXT}：报告未回答\n"
    ratings = {0: [True, True], 1: [False, False]}
    old_keys = [
        "facets", "declared", "truth_answered", "truth_missed", "truth_disputed",
        "declared_true", "silent_miss", "unknown_facets", "false_declared",
        "disputed_declared", "disputed_undeclared", "source", "measured",
    ]
    without = run(report, facets, ratings=ratings)["answer_coverage"]
    with_asked = run(report, facets, ratings=ratings, asked_ratings={0: [False, False], 1: [True, True]})["answer_coverage"]
    for key in old_keys:
        assert without[key] == with_asked[key], key


def test_d16_facet_agg_counts_new_keys():
    facets = [facet(0, F1_TEXT, "missing", declaration_in_query=False, declaration_text=F1_TEXT)]
    report = UNANSWERED + f"\n\n{DECL}\n- {F1_TEXT}：报告未回答\n"
    res = run(report, facets, asked_ratings={0: [False, False]})
    cov = res["answer_coverage"]
    assert cov["asked_truth_beyond"] == 1 and cov["oob_declared_lines"] == 1
