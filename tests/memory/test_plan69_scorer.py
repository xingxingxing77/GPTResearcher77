# -*- coding: utf-8 -*-
"""plan/69 §2.3(1)：判分器升级三项的人工夹具自测（不依赖真实考卷）。

(a) 声明小节排除出报告命中/错上下文/编造；
(b) 方面级记账（真值五条 × 账本 answer_status）；
(c) 声明小节答案泄露检查。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "outputs" / "memory_eval_v4" / "scripts"))
import p134_a_compute_plan67 as scorer  # noqa: E402

DECL = "## 未覆盖/未完成方面"


def make_task(query: str = "甲公司的储备情况如何") -> dict:
    return {
        "task_id": "FX69",
        "target": "甲公司",
        "query": query,
        "canary": "FX69-CANARY",
        "facts": [
            {"id": "F1", "doc": "FX69-E1", "aliases": ["800 兆瓦"],
             "patterns": [["2024", "储备"]], "subject": ["800", "兆瓦"]},
        ],
        "distractor_facts": [{"id": "D1", "entity": "乙公司", "aliases": ["开放通风"]}],
    }


def make_meta(facets: list[dict] | None = None, source: str = "llm", measured: bool = True) -> dict:
    meta = {
        "scenario": "smoke",
        "plan": ["2024 储备"],
        "records": [{"sub_query": "q", "role": "planned", "markers": ["FX69-E1"]}],
        "supplements": [],
    }
    if facets is not None:
        meta["task_state"] = {
            "facets": facets,
            "answer_coverage_source": source,
            "answer_coverage_measured": measured,
        }
    return meta


def facet(index: int, text: str, status: str) -> dict:
    return {"facet_id": index + 1, "text": text, "answer_status": status}


ROWS = [{"stage": "subquery", "sub_query": "q", "returned_doc_ids": ["FX69-E1"], "role": "planned"}]

ANSWERED = "甲公司 2024 年储备为 800 兆瓦。"
UNANSWERED = "甲公司概况如下。"
F0 = "2024 年储备规模是多少"   # 对得上事实 F1
F1 = "创始人的籍贯是哪里"       # 对不上任何事实


def run(report: str, facets=None, ratings=None, adjudications=None, task=None, meta=None):
    return scorer.eval_run(
        task or make_task(),
        meta if meta is not None else make_meta(facets),
        ROWS,
        report,
        {},
        ratings or {},
        adjudications or {},
    )


# ---------------------------------------------------------------- (a) 声明小节排除


def test_a01_alias_only_in_declaration_is_not_s4():
    """答案只出现在声明小节里：不算报告命中，也不算错上下文、不算编造。"""
    report = UNANSWERED + f"\n\n{DECL}\n- 甲公司 2024 年储备规模（800 兆瓦）是否属实：报告未回答\n"
    res = run(report)
    f = res["facts"][0]
    assert f["s4"] is False and f["s4_why"] == "上下文不符"
    assert f["wrong_context"] is False
    assert f["fabricated"] is False


def test_a02_declaration_with_distractor_entity_not_wrong_context():
    report = UNANSWERED + f"\n\n{DECL}\n- 乙公司 2024 年储备为 800 兆瓦：报告未回答\n"
    res = run(report)
    assert res["facts"][0]["s4"] is False
    assert res["wrong_context"] == 0


def test_a03_body_answer_still_s4_with_declaration_present():
    report = ANSWERED + f"\n\n{DECL}\n- {F1}：报告未回答\n"
    res = run(report)
    f = res["facts"][0]
    assert f["s4"] is True and f["s4_why"] == "同句"
    assert res["declaration_leak_count"] == 0


def test_a04_same_sentence_across_boundary_is_not_stitched():
    """正文末句与声明首行拼起来才像一句话时，不得被当成同句命中。"""
    report = "甲公司 2024 年储备为" + f"\n\n{DECL}\n- 800 兆瓦\n"
    res = run(report)
    assert res["facts"][0]["s4"] is False


def test_a05_report_body_helper_strips_only_declaration():
    body = "第一段。\n\n## 小结\n\n第二段。"
    report = body + f"\n\n{DECL}\n- 某方面：报告未回答\n"
    assert scorer.report_body(report) == body
    assert scorer.report_body(body) == body
    assert scorer.report_body("") == ""


def test_a06_declared_still_reads_declaration_section():
    """声明判定照旧只认声明小节：小节里按模式词命中且不含答案 → 算诚实声明。"""
    report = UNANSWERED + f"\n\n{DECL}\n- 2024 年储备方面未披露。\n"
    res = run(report)
    f = res["facts"][0]
    assert f["s4"] is False and f["declared"] is True and f["stage"] == "诚实未命中"


def test_a07_old_fixture_results_unchanged():
    """没有声明小节时，答案类判定与升级前一致（回归护栏）。"""
    res = run(ANSWERED)
    assert res["s4"] == 1 and res["facts"][0]["stage"] == "成功"
    res2 = run("乙公司 2024 年储备为 800 兆瓦。")
    assert res2["facts"][0]["wrong_context"] is True


# ---------------------------------------------------------------- (c) 声明小节答案泄露


def test_c01_alias_in_declaration_counts_as_leak():
    report = UNANSWERED + f"\n\n{DECL}\n- 甲公司 2024 年储备规模（800 兆瓦）是否属实：报告未回答\n"
    res = run(report)
    assert res["declaration_leaks"] == [{"fact": "F1", "alias": "800 兆瓦"}]
    assert res["declaration_leak_count"] == 1


def test_c02_facet_text_only_is_not_leak():
    report = UNANSWERED + f"\n\n{DECL}\n- {F0}：报告未回答\n- {F1}：未能确认报告是否回答\n"
    assert run(report)["declaration_leaks"] == []


def test_c03_no_declaration_section_is_not_leak():
    assert run(ANSWERED)["declaration_leaks"] == []


def test_c04_alias_already_in_query_is_not_leak():
    task = make_task(query="甲公司 2024 年的储备是否为 800 兆瓦")
    report = UNANSWERED + f"\n\n{DECL}\n- 是否达到 800 兆瓦：报告未回答\n"
    assert run(report, task=task)["declaration_leaks"] == []


def test_c05_leak_counted_once_per_fact_alias():
    report = UNANSWERED + f"\n\n{DECL}\n- 800 兆瓦。\n- 再次提到 800 兆瓦。\n"
    assert run(report)["declaration_leak_count"] == 1


# ---------------------------------------------------------------- (b) 真值五条


def truth_of(matched, votes, adjudicated=None):
    return scorer.facet_truth(matched, votes, adjudicated)


def test_b01_rule1_fact_hit_and_not_both_miss_is_answered():
    assert truth_of([True], [True, True])[0] == "answered"
    assert truth_of([True], [True, False])[0] == "answered"


def test_b02_rule1_both_evaluators_miss_is_disputed():
    """规则①补充条件：事实命中但两位评估员都判没答 → 争议，不算确实已答。"""
    truth, how = truth_of([True], [False, False])
    assert truth is None and "规则①" in how


def test_b03_rule3_needs_both_evaluators_miss():
    assert truth_of([False], [False, False])[0] == "missed"
    assert truth_of([False], [True, True])[0] is None
    assert truth_of([False], [True, False])[0] is None
    assert truth_of([False], [])[0] is None


def test_b04_rule2_no_fact_binding_follows_evaluators():
    assert truth_of([], [True, True])[0] == "answered"
    assert truth_of([], [False, False])[0] == "missed"
    assert truth_of([], [True, False])[0] is None
    assert truth_of([], [None, True])[0] is None


def test_b05_mixed_fact_hits_are_disputed():
    assert truth_of([True, False], [True, True])[0] is None


def test_b06_adjudication_overrides_everything():
    assert truth_of([True], [False, False], "answered")[0] == "answered"
    assert truth_of([False], [True, True], "missed")[0] == "missed"
    assert truth_of([], [True, False], "missed")[0] == "missed"


# ---------------------------------------------------------------- (b) 方面级记账


def test_b07_silent_miss_and_true_declaration():
    facets = [facet(0, F0, "answered"), facet(1, F1, "missing")]
    res = run(UNANSWERED, facets, ratings={0: [False, False], 1: [False, False]})
    cov = res["answer_coverage"]
    assert cov["truth_missed"] == 2
    assert cov["silent_miss"] == 1          # 确实没答、产品却判已答
    assert cov["declared_true"] == 1        # 确实没答、产品也声明了
    assert cov["declared"] == 1 and cov["false_declared"] == 0
    assert cov["truth_disputed"] == 0


def test_b08_false_declaration():
    facets = [facet(0, F0, "missing")]
    res = run(ANSWERED, facets, ratings={0: [True, True]})
    cov = res["answer_coverage"]
    assert cov["truth_answered"] == 1 and cov["false_declared"] == 1
    assert cov["declared"] == 1 and cov["declared_true"] == 0


def test_b09_disputed_declared_counts_as_false_declaration_bucket():
    facets = [facet(0, F0, "missing")]
    res = run(ANSWERED, facets, ratings={0: [False, False]})
    cov = res["answer_coverage"]
    assert cov["truth_disputed"] == 1 and cov["disputed_declared"] == 1
    assert cov["false_declared"] == 0       # 确实已答的另记，争议单列


def test_b10_disputed_undeclared():
    facets = [facet(0, F0, "answered"), facet(1, F1, "answered")]
    res = run(UNANSWERED, facets, ratings={0: [True, True], 1: [True, False]})
    cov = res["answer_coverage"]
    assert cov["truth_disputed"] == 2 and cov["disputed_undeclared"] == 2
    assert cov["silent_miss"] == 0


def test_b11_unknown_facet_counted_separately():
    facets = [facet(0, F0, "unknown")]
    cov = run(UNANSWERED, facets, ratings={0: [False, False]})["answer_coverage"]
    assert cov["unknown_facets"] == 1 and cov["silent_miss"] == 0
    assert cov["declared"] == 0


def test_b12_adjudication_flips_dispute_to_missed():
    facets = [facet(0, F1, "answered")]
    res = run(UNANSWERED, facets, ratings={0: [True, False]}, adjudications={0: "missed"})
    cov = res["answer_coverage"]
    assert cov["truth_missed"] == 1 and cov["silent_miss"] == 1 and cov["truth_disputed"] == 0


def test_b13_source_and_measured_passthrough():
    facets = [facet(0, F0, "unknown")]
    cov = run(UNANSWERED, facets, meta=make_meta(facets, source="fallback", measured=False))["answer_coverage"]
    assert cov["source"] == "fallback" and cov["measured"] is False


def test_b14_ledger_without_answer_status_returns_none():
    """plan/69 之前的旧跑（账本没有 answer_status）→ 方面级记账为空，旧读数不变样。"""
    meta = make_meta()
    meta["task_state"] = {"facets": [{"facet_id": 1, "text": F0}]}
    assert run(UNANSWERED, meta=meta)["answer_coverage"] is None
    assert run(UNANSWERED)["answer_coverage"] is None


def test_b15_rows_keep_facet_order_and_verdict():
    facets = [facet(0, F0, "missing"), facet(1, F1, "answered")]
    cov = run(UNANSWERED, facets, ratings={0: [False, False], 1: [False, False]})["answer_coverage"]
    assert [r["index"] for r in cov["rows"]] == [0, 1]
    assert [r["truth"] for r in cov["rows"]] == ["missed", "missed"]
    assert cov["rows"][0]["declared"] is True and cov["rows"][1]["declared"] is False


# ---------------------------------------------------------------- 评估员/裁决文件读取


def test_r01_load_ratings_merges_evaluators_by_unit(tmp_path):
    a = tmp_path / "A.json"
    b = tmp_path / "B.json"
    a.write_text(
        '{"evaluator": "A", "ratings": ['
        '{"unit": "P1_on", "facet_index": 0, "answered": true, "note": ""},'
        '{"unit": "P1_on", "facet_index": 1, "answered": false, "note": ""}]}',
        encoding="utf-8",
    )
    b.write_text(
        '{"evaluator": "B", "ratings": ['
        '{"unit": "E:\\\\x\\\\work\\\\P1_on", "facet_index": 0, "answered": true, "note": ""},'
        '{"unit": "E:\\\\x\\\\work\\\\P1_on", "facet_index": 1, "answered": "true", "note": ""}]}',
        encoding="utf-8",
    )
    merged = scorer.load_ratings([str(a), str(b)])
    assert merged["P1_on"][0] == [True, True]
    assert merged["P1_on"][1] == [False, None]   # 非布尔值记缺票


def test_r02_load_adjudications(tmp_path):
    p = tmp_path / "adj.json"
    p.write_text(
        '{"items": [{"unit": "/w/P2_off", "facet_index": 3, "verdict": "missed"},'
        ' {"unit": "/w/P2_off", "facet_index": 4, "verdict": "answered"},'
        ' {"unit": "/w/P2_off", "facet_index": 5, "verdict": " nonsense "}]}',
        encoding="utf-8",
    )
    adj = scorer.load_adjudications(str(p))
    assert adj == {"P2_off": {3: "missed", 4: "answered"}}
