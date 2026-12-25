# -*- coding: utf-8 -*-
"""plan/69 v3 §2.3(d)：判分器数字和单位记法统一夹具（不依赖真实考卷）。

证明：①记法统一让"别名中文单位、报告符号记法"的命中成立；②含"小时"的
普通词在统一前后匹配行为不变（不删内容词）；③数字边界防护保留；④回滚＝
清空表后行为回到统一前。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "outputs" / "评测资产" / "长期情景记忆" / "v4" / "scripts"))
import p130_d_wm_compute as base  # noqa: E402


def test_unification_matches_symbol_notation() -> None:
    """别名中文单位、报告用符号记法：统一后命中。"""
    assert base.alias_hit(base.norm("强度为 50 MPa"), ["50兆帕"]) is True
    assert base.alias_hit(base.norm("连续运行 1000 h"), ["1000小时"]) is True
    assert base.alias_hit(base.norm("气温 30℃"), ["30摄氏度"]) is True
    assert base.alias_hit(base.norm("装机 12 MW"), ["12兆瓦"]) is True


def test_unification_matches_reverse_notation() -> None:
    """反向同样成立：别名符号、报告中文单位。"""
    assert base.alias_hit(base.norm("强度为 50 兆帕"), ["50MPa"]) is True
    assert base.alias_hit(base.norm("连续运行 1000 小时"), ["1000h"]) is True


def test_common_word_with_hour_unchanged() -> None:
    """含"小时"的普通词（小时工）在统一前后行为一致——不删内容词。"""
    text = base.norm("团队小时工成本上升")
    assert base.alias_hit(text, ["小时工"]) is True
    saved = base._NOTATION_TABLE
    base._NOTATION_TABLE = []
    try:
        assert base.alias_hit(text, ["小时工"]) is True
    finally:
        base._NOTATION_TABLE = saved


def test_digit_boundary_preserved_after_unification() -> None:
    """统一后数字边界防护保留：别名"5吨"不得命中"15吨"。"""
    assert base.alias_hit(base.norm("共装载 15 吨"), ["5吨"]) is False
    assert base.alias_hit(base.norm("共装载 5 吨"), ["5吨"]) is True


def test_longest_first_kwh() -> None:
    """最长优先："千瓦时"整词换成 kWh，不做"千瓦→kW"的部分替换残留。"""
    assert base.unify_notation("充电 2 千瓦时") == "充电 2 kWh"


def test_rollback_empty_table_restores_old_behavior() -> None:
    """回滚＝清空表：别名中文单位不再命中符号记法（回到统一前）。"""
    saved = base._NOTATION_TABLE
    base._NOTATION_TABLE = []
    try:
        assert base.alias_hit(base.norm("强度为 50 MPa"), ["50兆帕"]) is False
    finally:
        base._NOTATION_TABLE = saved
