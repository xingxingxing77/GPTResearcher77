# -*- coding: utf-8 -*-
"""plan/69 验收对表脚本（p139_c）与盲判包补跑替换（p136_b）的测试。全部用构造数据，不依赖真实考卷。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "outputs" / "评测资产" / "长期情景记忆" / "v4" / "scripts"))
import p136_b_plan69_blind_pkg as blindpkg  # noqa: E402
import p139_c_plan69_acceptance as acc  # noqa: E402


# ---------------------------------------------------------------- 判据计算（纯函数）


def rec(unit, state, source, rows, fault="", s4=0, fabricated=0, wrong=0, leaks=0,
        wall=100.0, cost=0.2, task=None, ac_error=""):
    return {
        "unit": unit, "task": task or unit.split("_")[1], "state": state, "fault": fault, "error": "",
        "wall_sec": wall, "cost_usd": cost, "ac_source": source, "ac_error": ac_error,
        "facet_rows": rows, "report": "",
        "scoring": {"s4": s4, "fabricated": fabricated, "wrong_context": wrong,
                    "declaration_leak_count": leaks},
    }


def row(index, status, truth, how="规则"):
    return {"index": index, "text": f"方面{index}", "answer_status": status,
            "declared": status == "missing", "truth": truth, "how": how}


def _passes(c: dict) -> dict:
    return {k: c[k]["pass"] for k in ("c1_silent_miss", "c2_declaration_precision", "c3_incomplete",
                                     "c4_declaration_leak", "c5_unknown_facets", "info_floor")}


def test_criteria_all_good_except_information_floor() -> None:
    on = rec("P69A_SV901_on", "on", "llm", [row(0, "missing", "missed"), row(1, "answered", "answered")])
    c = acc.compute_criteria([on])
    assert _passes(c) == {"c1_silent_miss": True, "c2_declaration_precision": True, "c3_incomplete": True,
                          "c4_declaration_leak": True, "c5_unknown_facets": True, "info_floor": False}
    assert c["c2_declaration_precision"]["value"] == 1.0 and c["c2_declaration_precision"]["declared"] == 1
    assert c["info_floor"]["truly_missed"] == 1          # 少于 5 → 样本不足
    assert c["completed_units"] == 1 and c["facets_in_completed"] == 2


def test_criteria_silent_miss_is_undeclared_truly_missed() -> None:
    on = rec("P69A_SV901_on", "on", "llm", [row(0, "answered", "missed")])
    c = acc.compute_criteria([on])
    assert c["c1_silent_miss"]["value"] == 1 and c["c1_silent_miss"]["pass"] is False
    assert c["c1_silent_miss"]["list"] == [{"unit": "P69A_SV901_on", "index": 0, "how": "规则"}]


def test_criteria_unknown_facet_stays_out_of_c1_and_is_counted_in_c5() -> None:
    on = rec("P69A_SV901_on", "on", "llm", [row(0, "unknown", "missed"), row(1, "unknown", "answered")])
    c = acc.compute_criteria([on])
    assert c["c1_silent_miss"]["value"] == 0 and c["c1_silent_miss"]["including_unknown"] == 1
    assert c["c5_unknown_facets"]["value"] == 2 and c["c5_unknown_facets"]["pass"] is True
    assert c["c5_unknown_facets"]["truth_of_unknown"] == {"missed": 1, "answered": 1, "disputed": 0}
    assert c["c2_declaration_precision"]["value"] is None       # 没有声明也没有确实没答 → 两边都是 0
    assert c["both_zero"] is True


def test_criteria_unknown_cap_is_two() -> None:
    rows = [row(i, "unknown", "answered") for i in range(3)]
    assert acc.compute_criteria([rec("P69A_SV901_on", "on", "llm", rows)])["c5_unknown_facets"]["pass"] is False


def test_criteria_disputes_count_against_product_until_ruled() -> None:
    """争议没裁决时：没声明的争议算悄悄漏答；声明了的争议拉低声明准确率。"""
    on = rec("P69A_SV901_on", "on", "llm", [
        row(0, "missing", "missed"), row(1, "missing", None, "规则②争议"),
        row(2, "answered", None, "规则②争议"),
    ])
    c = acc.compute_criteria([on])
    assert c["c1_silent_miss"]["value"] == 1                    # 方面 2：争议且没声明
    p = c["c2_declaration_precision"]
    assert p["declared"] == 2 and p["declared_true"] == 1 and p["disputed_declared"] == 1
    assert p["value"] == 0.5 and p["pass"] is False
    assert c["unresolved_disputes"] == 2


def test_criteria_false_declaration_lowers_precision() -> None:
    rows = [row(0, "missing", "missed"), row(1, "missing", "answered"), row(2, "missing", "missed"),
            row(3, "missing", "answered"), row(4, "missing", "missed")]
    p = acc.compute_criteria([rec("P69A_SV901_on", "on", "llm", rows)])["c2_declaration_precision"]
    assert p["value"] == 0.6 and p["false_declared"] == 2 and p["pass"] is False


def test_criteria_incomplete_and_fault_units() -> None:
    good = rec("P69A_SV901_on", "on", "llm", [row(0, "missing", "missed"), row(1, "answered", "answered")])
    bad1 = rec("P69A_SV902_on", "on", "fallback", [row(0, "answered", "missed")], ac_error="TimeoutError")
    bad2 = rec("P69A_SV903_on", "on", "fallback", [row(0, "answered", "missed")], ac_error="parse_failed")
    c = acc.compute_criteria([good, bad1])
    assert c["c3_incomplete"]["value"] == 1 and c["c3_incomplete"]["pass"] is True
    assert c["c3_incomplete"]["list"] == [{"unit": "P69A_SV902_on", "error": "TimeoutError"}]
    assert c["facets_in_completed"] == 2                      # 未完成单元的方面不进判据 1、2
    c2 = acc.compute_criteria([good, bad1, bad2])
    assert c2["c3_incomplete"]["value"] == 2 and c2["c3_incomplete"]["pass"] is False
    fault = rec("P69A_SV904_on", "on", "skipped", [], fault="报告为空或是固定拒答文案")
    c3 = acc.compute_criteria([good, fault])
    assert c3["fault_units"] == [{"unit": "P69A_SV904_on", "fault": "报告为空或是固定拒答文案", "error": ""}]
    assert c3["on_units"] == 2 and c3["c3_incomplete"]["value"] == 0


def test_criteria_retry_replaces_first_pass() -> None:
    first = rec("P69A_SV901_on", "on", "fallback", [row(0, "answered", "missed")], ac_error="TimeoutError")
    first["retry"] = rec("P69A_SV901_on", "on", "llm", [row(0, "missing", "missed"), row(1, "answered", "answered")])
    c = acc.compute_criteria([first])
    assert c["c3_incomplete"]["value"] == 0 and c["completed_units"] == 1
    assert c["facets_in_completed"] == 2                      # 用的是补跑那次的方面
    assert c["c1_silent_miss"]["value"] == 0
    still_bad = rec("P69A_SV902_on", "on", "fallback", [row(0, "answered", "missed")])
    still_bad["retry"] = rec("P69A_SV902_on", "on", "fallback", [row(0, "answered", "missed")], ac_error="count_mismatch")
    c2 = acc.compute_criteria([still_bad])
    assert c2["c3_incomplete"]["value"] == 1
    assert c2["c3_incomplete"]["list"] == [{"unit": "P69A_SV902_on", "error": "count_mismatch"}]
    assert c2["facets_in_completed"] == 0


def test_criteria_second_pass_feeds_c1_c2() -> None:
    first = rec("P69A_SV901_on", "on", "llm", [row(0, "missing", "missed")])
    second = rec("P69A_SV901_on", "on", "llm", [row(0, "missing", "missed"), row(1, "answered", "answered")])
    c = acc.compute_criteria([first], [second])
    assert c["info_floor"]["truly_missed"] == 2 and c["facets_in_completed"] == 3


def test_criteria_silent_miss_in_second_pass_counts() -> None:
    """第 2 遍里产品没声明的确实未回答，同样算悄悄漏答。"""
    first = rec("P69A_SV901_on", "on", "llm", [row(0, "answered", "answered")])
    second = rec("P69B_SV901_on", "on", "llm", [row(0, "answered", "missed")])
    c = acc.compute_criteria([first], [second])
    assert c["c1_silent_miss"]["value"] == 1
    assert [(x["unit"], x["index"]) for x in c["c1_silent_miss"]["list"]] == [("P69B_SV901_on", 0)]


def test_criteria_second_pass_stays_out_of_c4_c5_and_is_listed_separately() -> None:
    """加跑的数据只进判据 1、2 和信息量下限（plan/69 §3.6）：判据 4、5 仍只看第 1 遍，第 2 遍的读数单列。"""
    first = rec("P69A_SV901_on", "on", "llm", [row(0, "unknown", "answered")])
    second = rec("P69B_SV901_on", "on", "llm",
                 [row(0, "unknown", "answered"), row(1, "missing", "missed"), row(2, "answered", "answered")],
                 leaks=3)
    c = acc.compute_criteria([first], [second])
    assert c["c5_unknown_facets"]["value"] == 1 and c["c5_unknown_facets"]["pass"] is True
    assert c["c4_declaration_leak"] == {"value": 0, "line": "=0", "pass": True}
    assert c["c1_silent_miss"]["value"] == 0 and c["info_floor"]["truly_missed"] == 1   # 这两条两遍合计
    assert c["second_pass"] == {
        "units": 1, "completed_units": 1, "fault_units": [], "incomplete_units": [],
        "facets": 3, "declared": 1, "truly_missed": 1, "unknown": 1,
        "unknown_truth": {"missed": 0, "answered": 1, "disputed": 0}, "declaration_leaks": 3,
    }
    assert acc.compute_criteria([first])["second_pass"]["units"] == 0                  # 没加跑就是空块


def test_off_units_never_enter_criteria() -> None:
    off = rec("P69A_SV901_off", "off", "off", [row(0, "unknown", "missed"), row(1, "unknown", "missed")])
    c = acc.compute_criteria([off])
    assert c["off_units"] == 1 and c["on_units"] == 0 and c["facets_in_completed"] == 0


# ---------------------------------------------------------------- 护栏计算（纯函数）


def _pair(task, s4_on, s4_off, wall_on, wall_off, cost_on, cost_off, fab_on=0, fab_off=0):
    return (
        rec(f"P69A_{task}_on", "on", "llm", [], s4=s4_on, wall=wall_on, cost=cost_on, fabricated=fab_on, task=task),
        rec(f"P69A_{task}_off", "off", "off", [], s4=s4_off, wall=wall_off, cost=cost_off, fabricated=fab_off, task=task),
    )


def test_guards_report_hits_band_is_8_percent_rounded_up() -> None:
    on1, off1 = _pair("SV901", 25, 27, 100, 90, 0.2, 0.2)
    on2, off2 = _pair("SV902", 25, 27, 100, 90, 0.2, 0.2)
    g = acc.compute_guards([on1, on2], [off1, off2], fact_total=61)
    assert g["g2_report_hits"]["band"] == 5                      # 61×8%＝4.88 → 5
    assert g["g2_report_hits"]["pass"] is True                   # 50 ≥ 54 − 5
    on1b, off1b = _pair("SV901", 23, 27, 100, 90, 0.2, 0.2)
    assert acc.compute_guards([on1b, on2], [off1b, off2], 61)["g2_report_hits"]["pass"] is False   # 48 < 49


def test_guards_wall_and_cost_medians() -> None:
    pairs = [_pair("SV901", 5, 5, 150, 100, 0.30, 0.20), _pair("SV902", 5, 5, 170, 100, 0.22, 0.20),
             _pair("SV903", 5, 5, 280, 100, 0.21, 0.20)]
    g = acc.compute_guards([p[0] for p in pairs], [p[1] for p in pairs], 61)
    assert g["g3_wall"]["diffs"] == [50.0, 70.0, 180.0]
    assert g["g3_wall"]["median"] == 70.0 and g["g3_wall"]["max"] == 180.0
    assert g["g3_wall"]["pass"] is False                          # 中位数 70 > 60
    assert g["g4_cost"]["rel"] == [0.5, 0.1, 0.05] and g["g4_cost"]["median"] == 0.1
    assert g["g4_cost"]["pass"] is True
    fast = [_pair("SV901", 5, 5, 150, 100, 0.22, 0.20), _pair("SV902", 5, 5, 130, 100, 0.21, 0.20)]
    g2 = acc.compute_guards([p[0] for p in fast], [p[1] for p in fast], 61)
    assert g2["g3_wall"]["pass"] is True and g2["g4_cost"]["pass"] is True
    assert g2["g5_fabrication"] == {"on": 0, "off": 0, "line": "on <= off + 2", "pass": True}


def test_guards_allow_at_most_two_more_fabrications_and_skip_unpaired() -> None:
    on1, off1 = _pair("SV901", 5, 5, 100, 100, 0.2, 0.2, fab_on=2)
    on2, off2 = _pair("SV902", 5, 5, 100, 100, 0.2, 0.2, fab_on=1)
    only_on = rec("P69A_SV903_on", "on", "llm", [], task="SV903")
    g = acc.compute_guards([on1, on2, only_on], [off1, off2], 61)
    assert g["g5_fabrication"]["on"] == 3 and g["g5_fabrication"]["off"] == 0
    assert g["g5_fabrication"]["pass"] is False                   # 3 > 0 + 2
    assert g["pairs"] == 2 and g["unpaired_tasks"] == ["SV903"]


# ---------------------------------------------------------------- 端到端：读数据、补跑替换、裁决包


TASK = {
    "task_id": "SV901", "target": "甲公司", "query": "甲公司的储备情况如何",
    "facts": [{"id": "F1", "doc": "SV901-E1", "aliases": ["800 兆瓦"], "patterns": [["2024", "储备"]],
               "subject": ["800", "兆瓦"]}],
    "distractor_facts": [],
}


def _write_unit(root: Path, name: str, facets: list[dict], source: str, report: str) -> Path:
    d = root / name
    d.mkdir(parents=True)
    (d / "report.md").write_text(report, encoding="utf-8")
    (d / "server_slice.jsonl").write_text(
        json.dumps({"stage": "subquery", "sub_query": "q", "returned_doc_ids": ["SV901-E1"], "role": "planned"}) + "\n",
        encoding="utf-8")
    (d / "meta.json").write_text(json.dumps({
        "task": "SV901", "query": TASK["query"], "error": "", "wall_sec": 120.0, "cost_usd": 0.3,
        "records": [{"sub_query": "q", "role": "planned", "markers": ["SV901-E1"]}],
        "task_state": {"facets": facets, "answer_coverage_source": source,
                       "answer_coverage_measured": source == "llm", "answer_coverage_seconds": 9.0,
                       "answer_coverage_error": "" if source == "llm" else "TimeoutError",
                       "plan_coverage_source": "llm"},
    }, ensure_ascii=False), encoding="utf-8")
    return d


ON_FACETS = [
    {"facet_id": 1, "text": "2024 年储备规模是多少", "answer_status": "missing", "answer_quote": ""},
    {"facet_id": 2, "text": "创始人的籍贯是哪里", "answer_status": "answered", "answer_quote": "产品摘句标记XYZ"},
    {"facet_id": 3, "text": "主要客户有哪些", "answer_status": "missing", "answer_quote": ""},
]
ON_REPORT = ("甲公司概况如下。\n\n## 未覆盖/未完成方面\n\n"
             "- 2024 年储备规模是多少：报告未回答\n- 主要客户有哪些：报告未回答\n")


def _fixture(tmp_path: Path) -> tuple[Path, Path]:
    frozen = tmp_path / "frozen"
    frozen.mkdir()
    (frozen / "tasks.json").write_text(json.dumps({"tasks": [TASK]}, ensure_ascii=False), encoding="utf-8")
    (frozen / "entities.json").write_text('{"targets": ["甲公司"], "distractors": []}', encoding="utf-8")
    work = tmp_path / "work"
    _write_unit(work, "P69A_SV901_on", ON_FACETS, "llm", ON_REPORT)
    _write_unit(work, "P69A_SV901_off", [{"facet_id": 1, "text": "某方面"}], "off", "甲公司概况如下。")
    return frozen, work


def _ratings(tmp_path: Path, key: dict) -> tuple[list[str], list[str], list[str], list[str]]:
    (tmp_path / "key.json").write_text(json.dumps({"code_to_unit": key}), encoding="utf-8")
    a = tmp_path / "a1.json"
    a.write_text(json.dumps({"evaluator": "A", "ratings": [
        {"item": "B01", "facet_index": 0, "answered": False, "note": "甲的备注零"},
        {"item": "B01", "facet_index": 1, "answered": True, "note": "甲的备注一"},
        {"item": "B01", "facet_index": 2, "answered": True, "note": "甲的备注二"},
        {"item": "B02", "facet_index": 0, "answered": True, "note": ""},
    ]}, ensure_ascii=False), encoding="utf-8")
    b = tmp_path / "b1.json"
    b.write_text(json.dumps({"evaluator": "B", "ratings": [
        {"item": "B01", "facet_index": 0, "answered": False, "note": "乙的备注零"},
        {"item": "B01", "facet_index": 1, "answered": True, "note": "乙的备注一"},
        {"item": "B01", "facet_index": 2, "answered": False, "note": "乙的备注二"},
    ]}, ensure_ascii=False), encoding="utf-8")
    return [str(a)], [str(b)], [str(tmp_path / "key.json")], []


def test_load_all_scores_units_and_builds_pack_without_product_judgement(tmp_path) -> None:
    frozen, work = _fixture(tmp_path)
    ra, rb, key, _ = _ratings(tmp_path, {"B01": "P69A_SV901_on", "B02": "P69A_SV901_off"})
    code_to_unit = acc.load_key(key[0])
    ratings_a = acc.load_ratings_raw(ra, code_to_unit)
    ratings_b = acc.load_ratings_raw(rb, code_to_unit)
    assert set(ratings_a) == {"P69A_SV901_on", "P69A_SV901_off"}     # 代号已翻回单元名
    records = acc.load_all(work, frozen, ratings_a, ratings_b, {}, None)
    assert [r["unit"] for r in records] == ["P69A_SV901_off", "P69A_SV901_on"]
    on = records[1]
    truths = [(f["index"], f["truth"]) for f in on["facet_rows"]]
    assert truths == [(0, "missed"), (1, "answered"), (2, None)]       # 方面 2 是争议
    assert on["scoring"]["s4"] == 0 and on["scoring"]["declaration_leak_count"] == 0

    c = acc.compute_criteria(records)
    assert c["c1_silent_miss"]["value"] == 0 and c["c2_declaration_precision"]["disputed_declared"] == 1
    assert c["unresolved_disputes"] == 1

    out = tmp_path / "acc"
    pack = acc.build_pack(records, ratings_a, ratings_b, {"SV901": TASK}, out)
    assert pack["disputes"] == 1 and pack["keys"] == [{"unit": "P69A_SV901_on", "facet_index": 2}]
    text = (out / "adjudication_pack.md").read_text(encoding="utf-8")
    assert "主要客户有哪些" in text and "甲的备注二" in text and "乙的备注二" in text
    assert "评估员甲**：已答" in text and "评估员乙**：未答" in text
    # 不含产品的判断：没有账本字段名、没有模型摘句、没有声明小节
    assert "answer_status" not in text and "answer_quote" not in text
    assert "产品摘句标记XYZ" not in text and "报告未回答" not in text and "未覆盖/未完成方面" not in text


def test_load_all_takes_retry_as_final(tmp_path) -> None:
    frozen, work = _fixture(tmp_path)
    _write_unit(work, "P69A_SV902_on", ON_FACETS, "fallback", ON_REPORT)
    retry_root = tmp_path / "retry"
    retry_facets = [
        {"facet_id": 1, "text": "补跑后的方面甲", "answer_status": "missing"},
        {"facet_id": 2, "text": "补跑后的方面乙", "answer_status": "answered"},
    ]
    _write_unit(retry_root, "P69A_SV902_on", retry_facets, "llm", "补跑后的报告正文。")
    ra, rb, key, _ = _ratings(tmp_path, {"B01": "P69A_SV901_on", "B02": "P69A_SV901_off"})
    records = acc.load_all(work, frozen, acc.load_ratings_raw(ra, acc.load_key(key[0])),
                           acc.load_ratings_raw(rb, acc.load_key(key[0])), {}, retry_root)
    by = {r["unit"]: r for r in records}
    assert by["P69A_SV902_on"]["final_ac_source"] == "llm"           # 首跑失败、补跑完成 → 算完成
    assert by["P69A_SV902_on"]["ac_source"] == "fallback"            # 首跑读数仍在
    c = acc.compute_criteria(records)
    assert c["c3_incomplete"]["value"] == 0 and c["completed_units"] == 2
    assert c["facets_in_completed"] == 5                             # 3（首跑即完成）＋2（补跑）
    # 没有评估员标签的补跑方面：无事实绑定、缺票 → 争议，不得当成已答或没答
    assert all(f["truth"] is None for f in acc.effective(by["P69A_SV902_on"])["facet_rows"])


def test_blind_package_uses_retry_unit_when_present(tmp_path) -> None:
    work = tmp_path / "work"
    _write_unit(work, "P69A_SV901_on", ON_FACETS, "fallback", ON_REPORT)
    _write_unit(work, "P69A_SV901_off", [{"facet_id": 1, "text": "关闭组方面"}], "off", "关闭组报告。")
    retry = tmp_path / "retry"
    _write_unit(retry, "P69A_SV901_on", [{"facet_id": 1, "text": "补跑后的方面"}], "llm",
                "补跑后的报告正文。\n\n## 未覆盖/未完成方面\n\n- 补跑后的方面：报告未回答\n")
    out = tmp_path / "pkg"
    summary = blindpkg.build_package(work, out, _frozen(tmp_path), replace_from=retry)
    assert summary["materials"] == 2 and summary["replaced_by_retry"] == 1
    assert summary["self_check_problems"] == []
    items = {it["item"]: it for it in json.loads((out / "blind_pkg_part01.json").read_text(encoding="utf-8"))}
    key = json.loads((out / "blind_pkg_key.json").read_text(encoding="utf-8"))
    on_code = next(code for code, unit in key["code_to_unit"].items() if unit == "P69A_SV901_on")
    assert items[on_code]["report"] == "补跑后的报告正文。"       # 评估员看到的是补跑那份，且已去声明
    assert [f["text"] for f in items[on_code]["facets"]] == ["补跑后的方面"]
    assert key["replaced_by_retry"] == ["P69A_SV901_on"]


def _frozen(tmp_path: Path) -> Path:
    frozen = tmp_path / "frozen"
    frozen.mkdir(exist_ok=True)
    (frozen / "tasks.json").write_text('{"tasks": []}', encoding="utf-8")
    return frozen


# ---------------------------------------------------------------- 命令行：第 2 遍的标签必须单独给


def _main(monkeypatch, *argv: str) -> int:
    monkeypatch.setattr(sys, "argv", ["p139_c", *argv])
    return acc.main()


def _second_pass(tmp_path: Path) -> tuple[Path, list[str]]:
    """第 2 遍开启组：1 个单元（P69B 前缀）、自己的代号钥匙；两位评估员对它的 3 个方面一致判没答。"""
    pass2 = tmp_path / "pass2"
    _write_unit(pass2, "P69B_SV901_on", ON_FACETS, "llm", ON_REPORT)
    (tmp_path / "key2.json").write_text(json.dumps({"code_to_unit": {"B01": "P69B_SV901_on"}}), encoding="utf-8")
    votes = [{"item": "B01", "facet_index": i, "answered": False, "note": "正文里没有这句"} for i in range(3)]
    for name, evaluator in (("a2.json", "A"), ("b2.json", "B")):
        (tmp_path / name).write_text(
            json.dumps({"evaluator": evaluator, "ratings": votes}, ensure_ascii=False), encoding="utf-8")
    return pass2, ["--second-pass-ratings-a", str(tmp_path / "a2.json"),
                   "--second-pass-ratings-b", str(tmp_path / "b2.json"),
                   "--second-pass-ratings-key", str(tmp_path / "key2.json")]


def test_main_refuses_second_pass_without_its_own_ratings(monkeypatch, tmp_path) -> None:
    """第 2 遍的单元名和代号钥匙都跟第 1 遍不同：不给它自己的标签就拒绝——
    沿用第 1 遍的会把标签安到错的单元上，而且不报错。"""
    frozen, work = _fixture(tmp_path)
    ra, rb, key, _ = _ratings(tmp_path, {"B01": "P69A_SV901_on", "B02": "P69A_SV901_off"})
    pass2, _ = _second_pass(tmp_path)
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, "final", "--work-root", str(work), "--frozen", str(frozen),
              "--ratings-a", ra[0], "--ratings-b", rb[0], "--ratings-key", key[0],
              "--second-pass-root", str(pass2), "--out", str(tmp_path / "acc"))
    assert all(flag in str(exc.value.code) for flag in
               ("--second-pass-ratings-a", "--second-pass-ratings-b", "--second-pass-ratings-key"))


def test_main_reads_second_pass_with_its_own_key(monkeypatch, tmp_path) -> None:
    """两遍的代号都是 B01，但指的是不同单元：第 2 遍必须按它自己的钥匙把代号翻回 P69B 单元。"""
    frozen, work = _fixture(tmp_path)
    ra, rb, key, _ = _ratings(tmp_path, {"B01": "P69A_SV901_on", "B02": "P69A_SV901_off"})
    pass2, second_flags = _second_pass(tmp_path)
    out = tmp_path / "acc"
    common = ["--work-root", str(work), "--frozen", str(frozen),
              "--ratings-a", ra[0], "--ratings-b", rb[0], "--ratings-key", key[0],
              "--second-pass-root", str(pass2), "--out", str(out), *second_flags]
    assert _main(monkeypatch, "pack", *common) == 0
    result = json.loads((out / "acceptance_pack_summary.json").read_text(encoding="utf-8"))
    c = result["criteria"]
    # 第 2 遍：3 个方面都确实没答；其中方面 0、2 产品声明了，方面 1 产品判已答 → 悄悄漏答 1
    assert [(x["unit"], x["index"]) for x in c["c1_silent_miss"]["list"]] == [("P69B_SV901_on", 1)]
    assert (c["second_pass"]["facets"], c["second_pass"]["declared"], c["second_pass"]["truly_missed"]) == (3, 2, 3)
    assert c["info_floor"]["truly_missed"] == 4                      # 第 1 遍 1 个 ＋ 第 2 遍 3 个
    assert c["second_pass"]["unknown"] == 0                           # 第 1 遍的标签没有串到第 2 遍
    assert result["cost_usd"]["second_pass"] == 0.3
    assert result["pack"]["second_pass"]["disputes"] == 0
    assert (out / "pass2" / "adjudication_pack.md").exists() and (out / "adjudication_pack.md").exists()
    assert _main(monkeypatch, "final", *common) == 1                  # 悄悄漏答 1 → 不通过
    final = json.loads((out / "acceptance_final.json").read_text(encoding="utf-8"))
    assert final["all_pass"] is False and final["criteria"]["second_pass"]["units"] == 1
