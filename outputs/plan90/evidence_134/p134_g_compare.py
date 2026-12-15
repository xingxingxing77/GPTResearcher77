# -*- coding: utf-8 -*-
"""plan/90：把整卷批读数与报告 127 基线并排，合成相对线和停止条件分类。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", required=True)
    args = parser.parse_args()
    here = Path(args.dir)
    before = load(here.parents[1] / "plan88" / "evidence_132" / "after88" / "readings_after88.json")
    after = load(here / "after90" / "readings_after90.json")

    def crit(reading: dict, name: str) -> dict:
        return reading["criteria"][name]

    comparisons = {
        "unknown_not_higher_than_before": {
            "kind": "防改坏",
            "step": "核对答案",
            "before": crit(before, "unknown_declarations_at_most_2")["value"],
            "after": crit(after, "unknown_declarations_at_most_2")["value"],
            "pass": crit(after, "unknown_declarations_at_most_2")["value"]
            <= crit(before, "unknown_declarations_at_most_2")["value"],
        },
        "plan_coverage_not_below_before_minus_1": {
            "kind": "防改坏",
            "step": "拆小问题（本轮未改）",
            "before": crit(before, "plan_coverage_at_least_35_of_36")["value"],
            "after": crit(after, "plan_coverage_at_least_35_of_36")["value"],
            "pass": crit(after, "plan_coverage_at_least_35_of_36")["value"]
            >= crit(before, "plan_coverage_at_least_35_of_36")["value"] - 1,
        },
        "fact_alias_not_below_before_minus_1": {
            "kind": "防改坏",
            "step": "写报告（本轮未改）",
            "before": crit(before, "fact_alias_hit_at_least_13_of_15")["value"],
            "after": crit(after, "fact_alias_hit_at_least_13_of_15")["value"],
            "pass": crit(after, "fact_alias_hit_at_least_13_of_15")["value"]
            >= crit(before, "fact_alias_hit_at_least_13_of_15")["value"] - 1,
        },
    }

    actions: dict[str, str] = {}
    for name, item in {**after["criteria"], **comparisons}.items():
        kind = item["kind"]
        if item["pass"] or kind == "记录项":
            continue
        if kind in ("修法目标", "冒充已答"):
            actions[name] = "撤销本轮产品改动"
        elif kind == "防改坏":
            base_name = {
                "unknown_not_higher_than_before": "unknown_declarations_at_most_2",
                "plan_coverage_not_below_before_minus_1": "plan_coverage_at_least_35_of_36",
                "fact_alias_not_below_before_minus_1": "fact_alias_hit_at_least_13_of_15",
            }.get(name, name)
            base_failed = base_name in before["criteria"] and not crit(before, base_name)["pass"]
            actions[name] = "记已知问题，不撤销" if base_failed else "撤销本轮产品改动"

    result = {
        "exam": before["exam"],
        "model": before["batch"]["model"],
        "before": {"pass": before["pass"], "batch": before["batch"], "criteria": before["criteria"],
                   "observation": before["observation"]},
        "after": {"pass": after["pass"], "batch": after["batch"], "criteria": after["criteria"],
                  "observation": after["observation"]},
        "comparisons": comparisons,
        "actions": actions,
        "verdict": "通过" if not actions else "不过",
    }
    (here / "final_readings.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"verdict": result["verdict"], "actions": actions}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
