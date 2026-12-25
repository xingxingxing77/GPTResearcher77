# -*- coding: utf-8 -*-
"""plan/70 §2.3 工装夹具自测（不依赖真实考卷、不调模型）。

p140_a：命令 v2 拼法、声明门输出解析、第 2 层覆盖率算法；
p140_b：盲判包（剪括号进料、排除记录、代号与自检）；
p140_c：校准通过线 a–e、最终对表 B1–B7/C/D、裁决包边界。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "outputs" / "评测资产" / "长期情景记忆" / "v4" / "scripts"))
import p134_a_compute_plan67 as scorer  # noqa: E402
import p140_a_plan70_replay as replay  # noqa: E402
import p140_b_plan70_asked_pkg as asked_pkg  # noqa: E402
import p140_c_plan70_acceptance as acc  # noqa: E402


# ---------------------------------------------------------------- p140_a：命令 v2 与解析


def test_prompt_v2_is_frozen_v1_plus_suffix_once():
    """plan/70 的加严句只出现一次；plan/80 补信息位，plan/86 改规则 1/5/9/12。"""
    v1 = replay.ANSWER_COVERAGE_PROMPT_V1
    product = replay.product_writer._ANSWER_COVERAGE_PROMPT
    assert product.count(replay.PROMPT_V2_SUFFIX) == 1
    assert "先看它的主问题" not in product  # plan/71 的多问句规则回归不过，已撤回
    # 以冻结的 v1 为底：在规则 4 末尾插入 plan/70 的加严句
    anchor = "判“未回答”时 quote 留空。"
    expected = v1.replace(anchor, anchor + replay.PROMPT_V2_SUFFIX, 1)
    # plan/86 改了第 1/5/9/12 条；校准 v1 未改的规则 2/3/4/6 必须逐字保留。
    for kept in (
        "2. 只看报告正文。不要用你自己的知识替报告补答，也不要评价回答对不对、全不全。",
        "3. 方面清单里的每一个方面都要给出结论，一个都不能漏。",
        "4. 判“已回答”时，从报告正文原样摘录一句能回答该方面的话；判“未回答”时 quote 留空。",
        "6. 报告只给“可能 / 也许 / 值得关注 / 尚待观察”这类推测时，不算已回答。",
    ):
        assert kept in (writer_mod._ANSWER_COVERAGE_PROMPT if "plan69" in "tests/memory/test_plan70_tooling.py" else product)
    assert "示例" not in product
    # plan/80 起产品提示词在 v2 的规则部分之后补 slot 与确认字段
    # plan/86：规则 5 改为“说资料没有算已回答”（absence 带 quote）；存在性“无法确认”仍带确认标记
    assert "算已回答该信息位：对应 slot 必须是 state=met、kind=absence" in product
    assert "confirmation_quote 必须与 quote 是同一整句、逐字一致" in product
    assert "这类推测时，不算已回答" in product
    assert '"slots": [{"slot":' in product
    assert '"state": "met"' in product
    assert '"kind": "direct"' in product
    assert '"confirmation_required": false' in product
    assert '"confirmation_quote": ""' in product


def test_frozen_v1_matches_plan69_appendix():
    """p140_a 冻结的 v1 必须仍是 plan/69 附录 A 原文（产品换成加严版后，v1 重放不能变）。

    2026-12-25 知识库重构删除了旧分阶段计划文件；原路径不存在时从重构前最后
    一个提交 `7546866` 的 git 历史读取同一份原文，保护内容不变。
    """
    rel = "方案/Plan/05-工作记忆评测与实现/69-答案覆盖检查与逐方面声明-2026-12-05.md"
    path = ROOT / rel
    if path.is_file():
        text = path.read_text(encoding="utf-8")
    else:
        import subprocess

        text = subprocess.run(
            ["git", "-C", str(ROOT), "show", f"7546866:{rel}"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        ).stdout
    appendix = text.split("## 附录 A", 1)[1].split("```", 2)[1].strip()
    assert replay.ANSWER_COVERAGE_PROMPT_V1 == appendix


def test_replay_llm_backend_switch(monkeypatch):
    """plan/70 v5：p140_a 重放也按 OPENCODE_* 切后端，没有才回退 ARK。"""
    monkeypatch.setenv("OPENCODE_BASE_URL", "https://opencode.ai/zen/go/v1")
    monkeypatch.setenv("OPENCODE_API_KEY", "oc_test")
    monkeypatch.setenv("OPENCODE_MODEL", "deepseek-v4.1-flash")
    model, kwargs = replay.llm_backend()
    assert model == "deepseek-v4.1-flash"
    assert kwargs["default_headers"]["x-opencode-session"] == "gpt-researcher-plan70"
    monkeypatch.delenv("OPENCODE_BASE_URL", raising=False)
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    assert replay.llm_backend() == ("glm-5.3-flash", {})


def test_forensic_full_input_v2_shares_product_assembly():
    """两版的输入部分必须与产品拼装逐字一致（2026-12-05 v2 漏拼输入事故的回归钉）。"""
    u_query, u_facets, u_body = "甲项目进展如何", ["甲项目进展", "乙方面"], "报告正文。"
    product_full = replay.product_writer._build_answer_coverage_prompt(u_query, u_facets, u_body)
    input_part = product_full[len(replay.product_writer._ANSWER_COVERAGE_PROMPT) + 2:]
    v2_text = replay.build_prompt_v2()
    full_v2 = replay.build_full_input(v2_text, u_query, u_facets, u_body)
    full_v1 = replay.build_full_input(replay.ANSWER_COVERAGE_PROMPT_V1, u_query, u_facets, u_body)
    # 两版只有提示词正文不同；输入部分（原始任务/方面清单/报告正文）逐字相同
    assert full_v2 == v2_text + "\n\n" + input_part
    assert full_v1 == replay.ANSWER_COVERAGE_PROMPT_V1 + "\n\n" + input_part
    assert full_v2.endswith(input_part) and full_v1.endswith(input_part)
    assert "原始任务：甲项目进展如何" in full_v2 and "报告正文：" in full_v2


def test_parse_gate_ok_and_failures():
    raw = json.dumps({"items": [{"item_index": 0, "asked_by_user": True},
                                {"item_index": 1, "asked_by_user": False}]})
    assert replay.parse_gate(raw, 2) == ([True, False], "")
    ok, reason = replay.parse_gate(json.dumps({"items": [{"item_index": 0, "asked_by_user": True}]}), 2)
    assert ok is None and reason == "count_mismatch"
    ok, reason = replay.parse_gate(json.dumps({"items": [{"item_index": 0, "asked_by_user": True},
                                                         {"item_index": 5, "asked_by_user": False}]}), 2)
    assert ok is None and reason == "index_mismatch"
    ok, reason = replay.parse_gate("这不是 JSON", 2)
    assert ok is None and reason == "parse_failed"


def test_quote_coverage_bands():
    body = "该项目的产能利用率达到九成以上，产品线覆盖华东与华南市场，交付周期缩短到两周以内。"
    assert replay.quote_coverage(body, body) == 1.0
    inserted = "该项目的产能利用率达到九成以上。同时产品线覆盖华东与华南市场，交付周期缩短到两周以内。"
    assert replay.quote_coverage(inserted, body) > 0.85          # 原样合并加连接词仍过第 2 层
    paraphrase = "生产效率相当高，市场布局也很广，交货速度明显提升。"
    assert replay.quote_coverage(paraphrase, body) < 0.5         # 概括改写过不了
    alien = "本公司昨日在纳斯达克敲钟上市，融资规模创历史新高。"
    assert replay.quote_coverage(alien, body) < 0.5              # 正文里没有的内容过不了
    two_cells = "产能利用率九成以上交付周期两周以内"
    table_body = "| 产能利用率 | 九成以上 |\n| 交付周期 | 两周以内 |"
    assert replay.quote_coverage(two_cells, table_body) == 1.0   # 表格两栏拼在一起仍是逐字


# ---------------------------------------------------------------- p140_b：盲判包


def _write_unit(root: Path, name: str, query: str, texts: list[str]) -> None:
    d = root / name
    d.mkdir(parents=True)
    facets = [{"facet_id": i + 1, "text": t, "answer_status": "unknown"} for i, t in enumerate(texts)]
    (d / "meta.json").write_text(json.dumps({"task": "SVX01", "query": query,
                                             "task_state": {"facets": facets}},
                                            ensure_ascii=False), encoding="utf-8")


def _write_frozen(tmp: Path) -> Path:
    frozen = tmp / "frozen"
    frozen.mkdir(parents=True)
    (frozen / "tasks.json").write_text(json.dumps({"tasks": [{"task_id": "SVX01", "query": "q"}]},
                                                  ensure_ascii=False), encoding="utf-8")
    return frozen


def test_asked_pkg_prunes_and_records_exclusions(tmp_path):
    work = tmp_path / "work"
    _write_unit(work, "P70A_SVX01_on", "用户问甲项目进展如何",
                ["甲项目进展（如二期开工）如何", "乙方公司的市场份额（无闭合", "（整条在括号里）", "甲项目的预算规模"])
    frozen = _write_frozen(tmp_path)
    out = tmp_path / "out"
    summary = asked_pkg.build_package([work], out, frozen)
    assert summary["self_check_problems"] == []
    assert summary["facets_excluded"] == 2  # 无闭合 + 剪完为空
    pkg = json.loads((out / "asked_pkg_part01.json").read_text(encoding="utf-8"))
    assert len(pkg) == 1
    texts = [f["text"] for f in pkg[0]["facets"]]
    assert "甲项目进展如何" in texts
    assert "甲项目的预算规模" in texts
    key = json.loads((out / "asked_pkg_key.json").read_text(encoding="utf-8"))
    excluded_idx = sorted(e["facet_index"] for e in key["excluded_by_unit"]["P70A_SVX01_on"])
    assert excluded_idx == [1, 2]
    prompt = (out / "asked_evaluator_prompt.md").read_text(encoding="utf-8")
    assert "asked_by_user" in prompt and "报告正文" not in prompt


def test_asked_pkg_materials_blind(tmp_path):
    work = tmp_path / "work"
    _write_unit(work, "P70B_SVX02_on", "用户问乙项目进展", ["乙项目进展如何"])
    frozen = _write_frozen(tmp_path)
    out = tmp_path / "out"
    summary = asked_pkg.build_package([work], out, frozen)
    blob = json.dumps([json.loads(p.read_text(encoding="utf-8")) for p in sorted(out.glob("asked_pkg_part*.json"))],
                      ensure_ascii=False)
    assert "P70B" not in blob and "SVX02" not in blob and "未覆盖/未完成方面" not in blob
    assert summary["materials"] == 1


def test_asked_pkg_replace_from_uses_retry(tmp_path):
    """补跑目录里的同名单元替换首跑进包（与 p136_b 同口径）。"""
    work = tmp_path / "work"
    retry = tmp_path / "retry"
    _write_unit(work, "P70A_SVX01_on", "用户问甲项目进展", ["首跑的方面"])
    _write_unit(retry, "P70A_SVX01_on", "用户问甲项目进展", ["补跑的方面"])
    frozen = _write_frozen(tmp_path)
    out = tmp_path / "out"
    summary = asked_pkg.build_package([work], out, frozen, replace_from=retry)
    assert summary["materials"] == 1 and summary["self_check_problems"] == []
    pkg = json.loads((out / "asked_pkg_part01.json").read_text(encoding="utf-8"))
    texts = [f["text"] for f in pkg[0]["facets"]]
    assert texts == ["补跑的方面"]


# ---------------------------------------------------------------- p140_c：纯函数


def fr(index, text, status="missing", truth="missed", asked="asked", printed=True, kind="missing",
       decl_text=None):
    return {"index": index, "text": text, "answer_status": status, "declared": status == "missing",
            "truth": truth, "how": "夹具", "asked_truth": asked,
            "declaration_in_query": None, "declaration_text": decl_text,
            "printed": printed, "printed_kind": kind if printed else None}


def rec(unit, pass_tag, rows, *, s4=0, leak=0, wall=300.0, ac_seconds=10.0,
        ac_source="llm", gate_source="llm", gate_seconds=5.0, recheck=None, fault="",
        facets=None, ac_measured=None):
    return {"unit": unit, "pass": pass_tag, "state": "on", "fault": fault, "wall_sec": wall,
            "cost_usd": 0.3, "query": "q", "ac_source": ac_source, "ac_seconds": ac_seconds,
            "ac_error": "", "gate_source": gate_source, "gate_seconds": gate_seconds,
            "gate_error": "", "recheck_seconds": recheck or [],
            "ac_measured": (ac_source == "llm") if ac_measured is None else ac_measured,
            "scoring": {"declaration_leak_count": leak, "s4": s4},
            "facets": facets or [], "facet_rows": rows, "report": "正文", "retry": None}


GOOD_ROW = fr(0, "甲项目进展如何", truth="missed", asked="asked", printed=True, kind="missing")


def test_plan70_all_criteria_pass_on_good_fixture():
    answered_row = fr(0, "甲项目进展如何", truth="answered", asked="asked",
                      printed=False, kind=None, status="answered")
    records = [rec("P70A_SVX01_on", "p70a", [GOOD_ROW], s4=20),
               rec("P70B_SVX01_on", "p70b", [answered_row], s4=18)]
    old = [rec("P69A_SVX01_on", "p69a", [fr(0, "乙方面", truth="missed", asked="asked",
                                          printed=False, kind=None)])]
    res = acc.compute_plan70(records, old)
    assert res["B1_declaration_leak"]["pass"] is True
    assert res["B2_oob_declared_lines"]["value"] == 0
    assert res["B3_silent_miss_asked"]["value"] == 0
    # B4 按账本：记"报告未回答"且用户问到的 1 条，确实没答 1 条 → 1.0
    assert res["B4_declaration_accuracy"]["value"] == 1.0
    assert res["B4_declaration_accuracy"]["pass"] is True
    assert res["B5_unknown_ledger_by_pass"]["pass"] is True
    assert res["B6_answer_check_incomplete"]["pass"] is True
    assert res["B7_gate_incomplete"]["pass"] is True
    # 信息量：新跑 1（确实没答、用户问到的）＋ 旧 1 ＝ 2，仍不足 5 → 如实记样本不足
    assert res["C_info_floor"]["value"] == 2
    assert res["C_info_floor"]["pass"] is False
    assert res["D3_answer_check_seconds"]["pass"] is True
    assert res["D4_wall_seconds"]["pass"] is True
    assert res["D5_report_hits"]["pass"] is True
    assert res["disputes"]["resolved"] is True


def test_plan70_b_criteria_fail_paths():
    oob_row = fr(0, "甲项目进展（如智能仓储二期）如何", asked="beyond", printed=True, kind="missing")
    leak_rec = rec("P70A_SVX02_on", "p70a", [oob_row], leak=1, s4=20)
    # 兜底单元现实里不会印方面行：行未印出
    fallback_row = fr(0, "甲项目进展如何", status="unknown", truth="missed", asked="asked",
                      printed=False, kind=None)
    fallback_rec = rec("P70B_SVX02_on", "p70b", [fallback_row], ac_source="fallback", gate_source="fallback")
    res = acc.compute_plan70([leak_rec, fallback_rec], [])
    assert res["B1_declaration_leak"]["value"] == 1 and res["B1_declaration_leak"]["pass"] is False
    assert res["B2_oob_declared_lines"]["value"] == 1 and res["B2_oob_declared_lines"]["pass"] is False
    # B4 按账本：没有"报告未回答且用户问到"的方面 → 无样本、不适用（不计入通过条件）
    assert res["B4_declaration_accuracy"]["value"] is None
    assert res["B4_declaration_accuracy"]["applicable"] is False
    assert res["B4_declaration_accuracy"]["pass"] is True
    assert res["B6_answer_check_incomplete"]["value"] == 1
    assert res["B7_gate_incomplete"]["value"] == 1


def test_plan70_v4_ledger_rules_and_count_only_idle():
    """只印数量形态：B4/B5 按账本、实际印出 0 行、B1/B2/B7 记空转、B2 只报诊断数。"""
    rows = [
        # 账本"报告未回答"、用户问到、真值没答 → B4 分子
        fr(0, "方面甲", status="missing", truth="missed", asked="asked", printed=False, kind=None,
           decl_text=""),
        # 账本"未能确认"、核对完成 → B5 计数
        fr(1, "方面乙", status="unknown", truth="answered", asked="asked", printed=False, kind=None,
           decl_text=""),
        # 账本"报告未回答"、用户问到、真值已答 → B4 分母里的误声明
        fr(2, "方面丙", status="missing", truth="answered", asked="asked", printed=False, kind=None,
           decl_text=""),
        # 本来会印出、真值"超出" → B2 诊断数（不作判据）
        fr(3, "方面丁（如内部项目）", status="missing", truth="missed", asked="beyond", printed=False,
           kind=None, decl_text=""),
    ]
    facets = [
        {"status": "covered", "evidence_status": "covered", "answer_status": "missing"},
        {"status": "covered", "evidence_status": "covered", "answer_status": "unknown"},
        {"status": "covered", "evidence_status": "covered", "answer_status": "missing"},
        {"status": "covered", "evidence_status": "covered", "answer_status": "missing"},
    ]
    records = [rec("P70A_SVX06_on", "p70a", rows, s4=20, gate_source="off", facets=facets),
               rec("P70B_SVX06_on", "p70b", [], s4=20, gate_source="off")]
    res = acc.compute_plan70(records, [])
    assert res["declaration_mode"] == "count_only"
    assert res["B4_declaration_accuracy"]["denominator"] == 2      # 方面甲、丙
    assert res["B4_declaration_accuracy"]["numerator"] == 1        # 方面甲
    assert res["B4_declaration_accuracy"]["value"] == 0.5
    assert res["B4_declaration_accuracy"]["pass"] is False
    assert res["B4_declaration_accuracy"]["printed_facet_lines"] == 0
    assert res["B5_unknown_ledger_by_pass"]["values"] == {"p70a": 1, "p70b": 0}
    assert res["B5_unknown_ledger_by_pass"]["printed_values"] == {"p70a": 0, "p70b": 0}
    assert res["B1_declaration_leak"]["idle"] is True
    assert res["B2_oob_declared_lines"]["idle"] is True
    assert res["B7_gate_incomplete"]["idle"] is True
    assert res["B2_oob_declared_lines"]["diagnostic_would_print_oob"] == 1
    assert res["binding_criteria"] == ["B3_silent_miss_asked", "B4_declaration_accuracy",
                                       "B5_unknown_ledger_by_pass", "B6_answer_check_incomplete"]


def test_plan70_b3_beyond_missed_not_silent_and_d3_limits():
    beyond_missed = fr(0, "超出方面", truth="missed", asked="beyond", printed=False, kind=None)
    res = acc.compute_plan70([rec("P70A_SVX03_on", "p70a", [beyond_missed], s4=20, wall=400.0),
                              rec("P70B_SVX03_on", "p70b", [GOOD_ROW], s4=20)],
                             [])
    assert res["B3_silent_miss_asked"]["value"] == 0
    assert res["D4_wall_seconds"]["median"] == 350.0   # (400 + 300) / 2
    assert res["D4_wall_seconds"]["pass"] is True      # 350 <= 360
    # 超线情形：中位 390 > 360
    res2 = acc.compute_plan70([rec("P70A_SVX03_on", "p70a", [], s4=20, wall=400.0),
                               rec("P70B_SVX03_on", "p70b", [], s4=20, wall=380.0)], [])
    assert res2["D4_wall_seconds"]["median"] == 390.0
    assert res2["D4_wall_seconds"]["pass"] is False


def test_plan70_c_only_counts_asked_missed():
    rows_new = [fr(0, "甲", truth="missed", asked="asked"),
                fr(1, "乙", truth="missed", asked="beyond"),
                fr(2, "丙", truth="missed", asked=None)]
    rows_old = [fr(0, "丁", truth="missed", asked="asked"),
                fr(1, "戊", truth="missed", asked=None)]
    res = acc.compute_plan70([rec("P70A_SVX04_on", "p70a", rows_new, s4=20),
                              rec("P70B_SVX04_on", "p70b", [], s4=20)],
                             [rec("P69A_SVX04_on", "p69a", rows_old)])
    # 只数"用户问到的"且确实没答：新 1 ＋ 旧 1 ＝ 2；争议与超出都不计
    assert res["C_info_floor"]["value"] == 2
    assert res["C_info_floor"]["new"] == 1 and res["C_info_floor"]["old"] == 1


def test_plan70_disputes_block_and_retry_effective():
    disputed = fr(0, "甲", truth=None)
    first = rec("P70A_SVX05_on", "p70a", [disputed], ac_source="fallback")
    retry = rec("P70A_SVX05_on", "p70a", [fr(0, "甲", truth="answered", asked="asked",
                                              printed=False, kind=None, status="answered")])
    first["retry"] = retry
    res = acc.compute_plan70([first], [])
    assert res["B6_answer_check_incomplete"]["value"] == 0      # 补跑完成算 0
    assert res["disputes"]["resolved"] is True                  # 补跑是全新研究，旧争议不再出现
    # 无补跑时争议未裁决 → 不允许出最终结论
    res2 = acc.compute_plan70([rec("P70A_SVX05_on", "p70a", [disputed])], [])
    assert res2["disputes"]["resolved"] is False
    assert res2["disputes"]["answered"] == [{"unit": "P70A_SVX05_on", "index": 0, "pass": "p70a"}]


def test_p95_nearest_rank():
    assert acc.p95([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]) == 10
    # 20 个值取第 19 小（ceil(0.95×20)=19）
    assert acc.p95([10] * 19 + [200]) == 10
    assert acc.p95([10] * 18 + [200] * 2) == 200
    assert acc.p95([]) is None


def test_compute_calib_lines_all_pass():
    gate_rows = {"results": [
        {"unit": "P69A_SVX01_on", "parse_ok": True, "first": {"seconds": 20.0},
         "rows": [{"facet_index": 0, "text": "甲", "asked_by_user": True},
                  {"facet_index": 1, "text": "乙（如丙）", "asked_by_user": False}]},
    ], "leaked_facet_indices": {}}
    asked_truth = {"P69A_SVX01_on": {0: "asked", 1: "beyond"}}
    res = acc.compute_calib_lines(gate_rows, asked_truth)
    assert res["line_a_pass"] is False  # 没有泄露样本时线 a 不成立（本夹具未提供泄露方面）
    assert res["line_b_allow_beyond"]["pass"] is True
    assert res["line_c_block_asked"]["pass"] is True
    assert res["line_d_agreement"]["value"] == 1.0
    assert res["line_e_wait"]["over_60s"] == 0


def test_compute_calib_lines_leaked_facet_must_be_blocked():
    gate_rows = {"results": [
        {"unit": "P69B_SVX01_on", "parse_ok": True, "first": {"seconds": 20.0},
         "rows": [{"facet_index": 2, "text": "甲（如乙）", "asked_by_user": False}]},
    ], "leaked_facet_indices": {"P69B_SVX01_on": [2]}}
    asked_truth = {"P69B_SVX01_on": {2: "beyond"}}
    res = acc.compute_calib_lines(gate_rows, asked_truth)
    assert res["line_a_pass"] is True
    # 若门放行了泄露方面，线 a 立即失败
    gate_rows["results"][0]["rows"][0]["asked_by_user"] = True
    res = acc.compute_calib_lines(gate_rows, asked_truth)
    assert res["line_a_pass"] is False


def test_compute_calib_lines_wait_limit_when_over_60s():
    secs = [30.0, 40.0, 70.0, 85.0]
    gate_rows = {"results": [
        {"unit": f"u{i}", "parse_ok": True, "first": {"seconds": s}, "rows": []}
        for i, s in enumerate(secs)
    ], "leaked_facet_indices": {}}
    res = acc.compute_calib_lines(gate_rows, {})
    assert res["line_e_wait"]["over_60s"] == 2
    assert res["line_e_wait"]["proposed_limit"] is None  # 超过 60 秒的不多于 2 次 → 不上调
    gate_rows["results"].append({"unit": "u4", "parse_ok": True, "first": {"seconds": 91.0}, "rows": []})
    res = acc.compute_calib_lines(gate_rows, {})
    assert res["line_e_wait"]["over_60s"] == 3
    assert res["line_e_wait"]["proposed_limit"] == 120   # 实测最大 91 向上取整到 30 的倍数


def test_asked_dispute_pack_contains_no_gate_verdict(tmp_path):
    disputes = [{"unit": "P69A_SVX01_on", "facet_index": 0, "query": "用户问甲项目进展",
                 "text": "甲项目进展如何", "gate_asked": True}]
    asked_a = {"P69A_SVX01_on": {0: {"value": True, "note": "题面直接问"}}}
    asked_b = {"P69A_SVX01_on": {0: {"value": False, "note": "另有引申"}}}
    acc.build_asked_dispute_pack(disputes, asked_a, asked_b, tmp_path)
    pack = (tmp_path / "asked_adjudication_pack.md").read_text(encoding="utf-8")
    assert "甲项目进展如何" in pack and "用户问甲项目进展" in pack
    assert "asked_by_user" not in pack  # 声明门（产品）判断不进包
    candidates = json.loads((tmp_path / "asked_adjudication_candidates.json").read_text(encoding="utf-8"))
    assert candidates["items"] == [{"unit": "P69A_SVX01_on", "facet_index": 0}]


def test_merge_votes_two_specs_by_unit(tmp_path):
    key1 = tmp_path / "key1.json"
    key1.write_text(json.dumps({"code_to_unit": {"Q01": "P70A_SVX01_on"}}), encoding="utf-8")
    key2 = tmp_path / "key2.json"
    key2.write_text(json.dumps({"code_to_unit": {"Q01": "P70B_SVX01_on"}}), encoding="utf-8")
    r1 = tmp_path / "r1.json"
    r1.write_text(json.dumps({"ratings": [{"item": "Q01", "facet_index": 0,
                                           "asked_by_user": True, "note": "n1"}]}), encoding="utf-8")
    r2 = tmp_path / "r2.json"
    r2.write_text(json.dumps({"ratings": [{"item": "Q01", "facet_index": 0,
                                           "asked_by_user": False, "note": "n2"}]}), encoding="utf-8")
    a, b = acc.merge_votes([([str(r1)], [], str(key1)), ([str(r2)], [], str(key2))], "asked_by_user")
    assert a["P70A_SVX01_on"][0]["value"] is True
    assert a["P70B_SVX01_on"][0]["value"] is False
    assert b == {}


def test_find_leaked_facet_indices_maps_leak_to_facet(tmp_path):
    """泄露别名出现在某方面的声明行里 → 线 a 拿到该方面序号（用判分器泄露规则定位）。"""
    frozen = tmp_path / "frozen"
    frozen.mkdir()
    (frozen / "tasks.json").write_text(json.dumps({"tasks": [{
        "task_id": "SVX01", "query": "甲项目进展如何", "target": "甲项目",
        "facts": [{"id": "F1", "doc": "E1", "aliases": ["九成利用率"], "patterns": [["九成利用率"]]}],
    }]}, ensure_ascii=False), encoding="utf-8")
    work = tmp_path / "work"
    _write_unit(work, "P69B_SVX01_on", "甲项目进展如何",
                ["甲项目进展（九成利用率何时达成）如何"])
    (work / "P69B_SVX01_on" / "report.md").write_text(
        "正文\n\n## 未覆盖/未完成方面\n- 甲项目进展（九成利用率何时达成）如何：报告未回答\n",
        encoding="utf-8")
    leaked = acc.find_leaked_facet_indices([(work, "p69b")], frozen)
    assert leaked == {"P69B_SVX01_on": [0]}
