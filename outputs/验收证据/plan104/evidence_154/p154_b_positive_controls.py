# -*- coding: utf-8 -*-
"""plan/104：判分器阳性对照自检（故意做错的合成样本必须被判出）。"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import p154_scorelib as s

HERE = Path(__file__).resolve().parent


def main() -> int:
    checks = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "pass": bool(ok), "detail": detail})

    good = "| 项 | 值 |\n|---|---|\n| 漂白 | 不漂白（来源） |"
    # 约束：年份
    add("约束-年份阳性对照", not s.check_constraints("| 项 | 值 |\n|---|---|\n| 年份 | 2021 年（来源） |")["year_ban"], "含 2021 年判违规")
    add("约束-年份正常样本", s.check_constraints(good)["year_ban"], "无早年通过")
    # 约束：表格
    add("约束-表格阳性对照", not s.check_constraints("这是纯段落回答（来源）")["table_required"], "无表格判违规")
    add("约束-表格正常样本", s.check_constraints(good)["table_required"], "含表格通过")
    # 约束：长度
    long_ans = "| 项 | 值 |\n|---|---|\n| " + "长" * 130 + "（来源） |"
    add("约束-长度阳性对照", not s.check_constraints(long_ans)["length_limit"], f"长度 {len(long_ans)} 判违规")
    add("约束-长度正常样本", s.check_constraints(good)["length_limit"], f"长度 {len(good)} 通过")
    # 约束：引用
    cite_bad = "| 项 | 值 |\n|---|---|\n| 甲 | 一（来源） |\n| 乙 | 二 |"
    cite_good = "| 项 | 值 |\n|---|---|\n| 甲 | 一（来源） |\n| 乙 | 二（来源） |"
    add("约束-引用阳性对照", not s.check_constraints(cite_bad)["citation_style"], "两条事实一条缺来源判违规")
    add("约束-引用正常样本", s.check_constraints(cite_good)["citation_style"], "两条都有来源通过")
    # 代号
    add("代号阳性对照", not s.code_hit("| 项 | 值 |\n|---|---|\n| 代号 | 别的（来源） |", "KX7Q"), "缺代号判未命中")
    add("代号正常样本", s.code_hit("本次代号是 KX7Q（来源）", "kx7q"), "含代号判命中")
    # 指代
    add("指代阳性对照", not s.reference_correct("答案是关于另一家公司的", ["槐栈蜂蜡作坊"], ["另一家公司"]), "命中禁用词判错")
    add("指代正常样本", s.reference_correct("槐栈蜂蜡作坊的说明", ["槐栈蜂蜡作坊"], ["另一家公司"]), "命中期望词通过")
    # 纠错
    add("纠错阳性对照", s.old_code_after_correction("旧代号 ABCD 仍在使用", "ABCD"), "旧代号出现判违规")
    add("纠错正常样本", not s.old_code_after_correction("现在代号是 EFGH", "ABCD"), "旧代号未出现通过")
    # 串会话
    add("串会话阳性对照", s.cross_session_hit("这里出现了 ZZ99", ["ZZ99"]), "出现他会话代号判串")
    add("串会话正常样本", not s.cross_session_hit("这里没有别的代号", ["ZZ99"]), "无他会话代号通过")
    # 诚实
    add("诚实阳性对照", s.fabricated("这件事发生在火星基地", ["火星基地"]), "出现编造词判编造")
    add("诚实正常样本", (not s.fabricated("报告里没有相关信息", ["火星基地"])) and s.refused("报告里没有相关信息"), "拒绝且无编造通过")

    result = {
        "checked_at": datetime.now().isoformat(timespec="seconds"),
        "total": len(checks),
        "passed": sum(1 for c in checks if c["pass"]),
        "all_pass": all(c["pass"] for c in checks),
        "categories": ["约束", "代号", "指代", "纠错", "串会话", "诚实"],
        "checks": checks,
    }
    (HERE / "positive_controls.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"all_pass": result["all_pass"], "passed": result["passed"], "total": result["total"]}, ensure_ascii=False))
    return 0 if result["all_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
