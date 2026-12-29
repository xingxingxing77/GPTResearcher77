# -*- coding: utf-8 -*-
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "outputs" / "评测资产" / "长期情景记忆" / "v4" / "scripts"))
import p130_d_wm_compute as base  # noqa: E402


def test_unification_matches_symbol_notation() -> None:
    assert base.alias_hit(base.norm("强度为 50 MPa"), ["50兆帕"]) is True
    assert base.alias_hit(base.norm("连续运行 1000 h"), ["1000小时"]) is True
    assert base.alias_hit(base.norm("气温 30℃"), ["30摄氏度"]) is True
    assert base.alias_hit(base.norm("装机 12 MW"), ["12兆瓦"]) is True


def test_unification_matches_reverse_notation() -> None:
    assert base.alias_hit(base.norm("强度为 50 兆帕"), ["50MPa"]) is True
    assert base.alias_hit(base.norm("连续运行 1000 小时"), ["1000h"]) is True


def test_common_word_with_hour_unchanged() -> None:
    text = base.norm("团队小时工成本上升")
    assert base.alias_hit(text, ["小时工"]) is True
    saved = base._NOTATION_TABLE
    base._NOTATION_TABLE = []
    try:
        assert base.alias_hit(text, ["小时工"]) is True
    finally:
        base._NOTATION_TABLE = saved


def test_digit_boundary_preserved_after_unification() -> None:
    assert base.alias_hit(base.norm("共装载 15 吨"), ["5吨"]) is False
    assert base.alias_hit(base.norm("共装载 5 吨"), ["5吨"]) is True


def test_longest_first_kwh() -> None:
    assert base.unify_notation("充电 2 千瓦时") == "充电 2 kWh"


def test_rollback_empty_table_restores_old_behavior() -> None:
    saved = base._NOTATION_TABLE
    base._NOTATION_TABLE = []
    try:
        assert base.alias_hit(base.norm("强度为 50 MPa"), ["50兆帕"]) is False
    finally:
        base._NOTATION_TABLE = saved
