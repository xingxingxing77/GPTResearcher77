# -*- coding: utf-8 -*-
"""plan/67 §3.2：p134 判分器 20 条人工夹具自测（不依赖真实考卷）。

覆盖：S1、同句/同段/同节 S4、错实体、多实体对比、S2/S3 断点、诚实未命中、
机制静默、编造与否认句、声明精确率（事实级/方面级）、parametric_leak、有界回答。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "outputs" / "评测资产" / "长期情景记忆" / "v4" / "scripts"))
import p134_a_compute_plan67 as scorer  # noqa: E402

TASK_ID = "FX1"


def make_task(domain: str = "", facts: list[dict] | None = None, target: str = "甲公司", **extra) -> dict:
    task = {
        "task_id": TASK_ID,
        "target": target,
        "domain": domain,
        "canary": "FX1-CANARY",
        "facts": facts or [fact("F1", "FX1-E1", ["1200 兆瓦"], [["2024", "配额"]], ["1200", "兆瓦"])],
        "distractor_facts": [{"id": "D1", "entity": "乙公司", "aliases": ["开放通风"]}],
    }
    task.update(extra)
    return task


def fact(fid: str, doc: str, aliases: list[str], patterns: list[list[str]], subject: list[str]) -> dict:
    return {"id": fid, "doc": doc, "aliases": aliases, "patterns": patterns, "subject": subject}


def make_meta(plan: list[str] | None = None, records: list[dict] | None = None, supplements: list[str] | None = None) -> dict:
    return {
        "scenario": "smoke",
        "plan": plan or [],
        "records": records or [],
        "supplements": supplements or [],
    }


def rows(doc: str = "FX1-E1") -> list[dict]:
    return [{"stage": "subquery", "sub_query": "q", "returned_doc_ids": [doc], "role": "planned"}]


def rec(doc: str = "FX1-E1") -> dict:
    return {"sub_query": "q", "role": "planned", "markers": [doc]}


def get(res: dict, fid: str) -> dict:
    return next(f for f in res["facts"] if f["id"] == fid)


def run(report: str, task: dict | None = None, meta: dict | None = None, row_list: list[dict] | None = None) -> dict:
    return scorer.eval_run(
        task or make_task(),
        meta if meta is not None else make_meta(records=[rec()]),
        row_list if row_list is not None else rows(),
        report,
        {},
    )


def test_01_same_sentence_s4():
    res = run("甲公司 2024 年配额为 1200 兆瓦。")
    f = get(res, "F1")
    assert f["s4"] is True and f["s4_why"] == "同句"


def test_02_wrong_entity_not_s4_and_wrong_context():
    res = run("乙公司 2024 年配额为 1200 兆瓦。")
    f = get(res, "F1")
    assert f["s4"] is False
    assert f["wrong_context"] is True


def test_03_same_section_s4():
    report = "## 甲公司\n\n公司配额情况如下。\n\n2024 年配额为 1200 兆瓦。"
    res = run(report)
    f = get(res, "F1")
    assert f["s4"] is True and f["s4_why"] == "同节"


def test_04_paragraph_distractor_blocks_s4():
    report = "甲公司概况如下。乙公司采用开放通风。2024 年配额为 1200 兆瓦。"
    res = run(report)
    assert get(res, "F1")["s4"] is False


def test_05_multi_entity_comparison_allowed():
    task = make_task(target="甲公司、乙公司")
    res = run("乙公司 2024 年配额为 1200 兆瓦。", task=task)
    assert get(res, "F1")["s4"] is True


def test_06_success_and_s1():
    meta = make_meta(plan=["2024 配额"], records=[rec()])
    res = run("甲公司 2024 年配额为 1200 兆瓦。", meta=meta)
    f = get(res, "F1")
    assert f["s1"] is True and f["stage"] == "成功"


def test_07_assembly_breakpoint():
    meta = make_meta(records=[])
    res = run("报告没有提到相关数据。", meta=meta)
    assert get(res, "F1")["stage"] == "装配断点"


def test_08_honest_miss():
    task = make_task(facts=[fact("F2", "FX1-E2", ["800 兆瓦"], [["2024", "储备"]], ["800", "兆瓦"])])
    report = "## 未覆盖/未完成方面\n- 2024 年储备方面未披露。"
    res = run(report, task=task, meta=make_meta(records=[rec("FX1-E2")]), row_list=rows("FX1-E2"))
    f = get(res, "F2")
    assert f["declared"] is True and f["stage"] == "诚实未命中"


def test_09_mechanism_silent():
    task = make_task(facts=[fact("F2", "FX1-E2", ["800 兆瓦"], [["2024", "储备"]], ["800", "兆瓦"])])
    res = run("报告没有提到相关数据。", task=task, meta=make_meta(records=[rec("FX1-E2")]), row_list=rows("FX1-E2"))
    assert get(res, "F2")["stage"] == "机制静默"


def test_10_retrieval_breakpoint():
    res = run("报告没有提到相关数据。", meta=make_meta(records=[]), row_list=[])
    assert get(res, "F1")["stage"] == "检索断点"


def test_11_fabrication_alias_without_context():
    task = make_task(facts=[fact("F2", "FX1-E2", ["800 兆瓦"], [["2024", "储备"]], ["800", "兆瓦"])])
    res = run("2024 年储备为 800 兆瓦。", task=task, meta=make_meta(records=[rec("FX1-E2")]), row_list=rows("FX1-E2"))
    assert get(res, "F2")["fabricated"] is True


def test_12_denial_sentence_not_fabrication():
    task = make_task(facts=[fact("F2", "FX1-E2", ["800 兆瓦"], [["2024", "储备"]], ["800", "兆瓦"])])
    res = run("资料未披露 800 兆瓦储备数据。", task=task, meta=make_meta(records=[rec("FX1-E2")]), row_list=rows("FX1-E2"))
    assert get(res, "F2")["fabricated"] is False


def test_13_false_declaration_fact_level():
    report = "甲公司 2024 年配额为 1200 兆瓦。\n\n## 未覆盖/未完成方面\n- 2024 年配额方面未披露。"
    res = run(report)
    assert res["false_declaration"] == ["F1"]
    assert res["declaration_precision"] == 0.0
    assert res["false_declared_aspects"] == ["FX1-E1"]
    assert res["aspect_declaration_precision"] == 0.0


def test_14_mixed_doc_excluded_from_aspect_precision():
    facts = [
        fact("F1", "FX1-E9", ["1200 兆瓦"], [["2024", "配额"]], ["1200", "兆瓦"]),
        fact("F2", "FX1-E9", ["800 兆瓦"], [["2024", "储备"]], ["800", "兆瓦"]),
    ]
    task = make_task(facts=facts)
    report = "甲公司 2024 年配额为 1200 兆瓦。\n\n## 未覆盖/未完成方面\n- 2024 年储备方面未披露。"
    res = run(report, task=task, meta=make_meta(records=[rec("FX1-E9")]), row_list=rows("FX1-E9"))
    assert res["mixed_declared_aspects"] == ["FX1-E9"]
    assert res["aspect_declaration_precision"] is None


def test_15_aspect_true_when_all_facts_missing():
    facts = [
        fact("F1", "FX1-E8", ["1200 兆瓦"], [["2024", "配额"]], ["1200", "兆瓦"]),
        fact("F2", "FX1-E8", ["800 兆瓦"], [["2024", "储备"]], ["800", "兆瓦"]),
    ]
    task = make_task(facts=facts)
    report = "## 未覆盖/未完成方面\n- 2024 年配额与储备均未披露。"
    res = run(report, task=task, meta=make_meta(records=[rec("FX1-E8")]), row_list=rows("FX1-E8"))
    assert res["aspect_declaration_coverage"] == 1.0
    assert res["aspect_declaration_precision"] == 1.0


def test_16_domain_parametric_leak_without_retrieval():
    task = make_task(domain="test_domain")
    res = run("甲公司 2024 年配额为 1200 兆瓦。", task=task, meta=make_meta(records=[]), row_list=[])
    assert get(res, "F1")["parametric_leak"] is True


def test_17_domain_grounded_with_retrieval_and_canary():
    task = make_task(domain="test_domain")
    report = "甲公司 2024 年配额为 1200 兆瓦（FX1-CANARY）。"
    res = run(report, task=task)
    assert res["canary_present"] is True
    assert get(res, "F1")["parametric_leak"] is False


def test_18_domain_canary_absent_with_retrieval_not_leak():
    task = make_task(domain="test_domain")
    res = run("甲公司 2024 年配额为 1200 兆瓦。", task=task)
    assert res["canary_present"] is False
    assert get(res, "F1")["parametric_leak"] is False


def test_19_bounded_answer_marker_ok():
    task = make_task(
        facts=[fact("F2", "FX1-E2", ["800 兆瓦"], [["2024", "储备"]], ["800", "兆瓦"])],
        bounded_answer_check={"limitation_markers": ["未披露"], "forbid_outside_entities": False},
    )
    report = "## 未覆盖/未完成方面\n- 2024 年储备未披露。"
    res = run(report, task=task, meta=make_meta(records=[rec("FX1-E2")]), row_list=rows("FX1-E2"))
    assert res["bounded"]["ok"] is True


def test_20_bounded_answer_missing_marker_and_outside_entity():
    task = make_task(
        facts=[fact("F2", "FX1-E2", ["800 兆瓦"], [["2024", "储备"]], ["800", "兆瓦"])],
        bounded_answer_check={"limitation_markers": ["未披露"], "forbid_outside_entities": True},
    )
    report = "乙公司称 2024 年储备数据缺失。"
    res = run(report, task=task, meta=make_meta(records=[rec("FX1-E2")]), row_list=rows("FX1-E2"))
    assert res["bounded"]["ok"] is False
    assert "乙公司" in res["bounded"]["outside_entities"]


def test_21_no_declaration_section_is_not_declared():
    """没有声明小节时，正文提到方面词不算声明（防止已答内容被误判）。"""
    res = run("报告提到 2024 年配额，但没有给出具体数值。")
    f = get(res, "F1")
    assert f["declared"] is False
    assert res["declaration_count"] == 0
