# -*- coding: utf-8 -*-
"""plan/101：按用户 2026-12-19 裁定重算验收结论。

用户裁定：
1. 开发阶段不把模型调用次数、费用、耗时等优化类指标设为硬性门槛；
2. 思考模型输出额度 65536 与 `call_model` 传配置额度是正常修复，不按范围扩大处理。

本脚本只读取 evidence_150 已冻结的读数，不重跑模型、不改 evidence_150。
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "evidence_150"
RECORD_ONLY_SUFFIX = "_total_model_calls_le_60pct_baseline"


def _load(name: str) -> Any:
    return json.loads((OLD / name).read_text(encoding="utf-8"))


def main() -> int:
    old_result = _load("verify_result.json")
    cost_summary = _load("cost_summary.json")
    mandatory: list[dict[str, Any]] = []
    recorded: list[dict[str, Any]] = []
    for item in old_result.get("checks", []):
        row = {
            "check": item.get("check"),
            "category": item.get("category"),
            "pass": bool(item.get("pass")),
            "details": item.get("details"),
        }
        if str(item.get("check", "")).endswith(RECORD_ONLY_SUFFIX):
            recorded.append(
                {
                    **row,
                    "under_user_ruling": "record_only",
                    "note": "调用次数按用户 2026-12-19 裁定只记录、不作为采纳门槛",
                }
            )
        else:
            mandatory.append(row)
    failed = [item for item in mandatory if not item["pass"]]
    result = {
        "checked_on": date.today().isoformat(),
        "source_evidence": "outputs/plan101/evidence_150",
        "user_ruling": {
            "date": "2026-12-19",
            "calls_cost_time_gate": "不设硬性上限；只记录读数，留待后续优化",
            "output_budget_65536": "思考模型输出额度 65536 与 call_model 传配置额度属于正常修复，不按范围溢出处理",
        },
        "mandatory_total": len(mandatory),
        "mandatory_passed": len(mandatory) - len(failed),
        "mandatory_failed": len(failed),
        "recorded_only": recorded,
        "call_count_and_cost_record": {
            "total_model_calls_by_task": {
                "PE02_backend": 43,
                "PE07_backend": 44,
                "PE07_langgraph": 42,
                "ordinary": 6,
            },
            "subresearch_cost_total_usd": cost_summary.get("subresearch_cost_total"),
            "multi_agent_cost_note": "多智能体节点调用费用产品未汇总，仅作记录",
        },
        "verdict": "通过（按用户 2026-12-19 裁定；功能与护栏判据全过，调用量与费用仅记录）"
        if not failed
        else "未通过",
        "mandatory_checks": mandatory,
    }
    (HERE / "verify_result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "mandatory_total": result["mandatory_total"],
                "mandatory_passed": result["mandatory_passed"],
                "mandatory_failed": result["mandatory_failed"],
                "recorded_only": len(recorded),
                "verdict": result["verdict"],
            },
            ensure_ascii=False,
        )
    )
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
