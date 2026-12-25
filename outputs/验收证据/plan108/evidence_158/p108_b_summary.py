# -*- coding: utf-8 -*-
"""plan/108 任务 7：从 PE02 时间线按用途汇总调用次数、耗时、费用。"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> int:
    timeline = json.loads((HERE / "timeline.json").read_text(encoding="utf-8"))
    model_rows = timeline.get("model") or []
    total_calls = sum(int(row.get("calls") or 0) for row in model_rows)
    total_seconds = round(sum(float(row.get("total_seconds") or 0.0) for row in model_rows), 4)
    total_cost = round(sum(float(row.get("cost_usd") or 0.0) for row in model_rows), 6)
    summary = {
        "task_id": timeline.get("task_id"),
        "total_seconds": timeline.get("total_seconds"),
        "model_calls": total_calls,
        "model_seconds": total_seconds,
        "model_cost_usd": total_cost,
        "by_purpose": [
            {
                "purpose": row.get("step"),
                "calls": int(row.get("calls") or 0),
                "total_seconds": float(row.get("total_seconds") or 0.0),
                "failures": int(row.get("failures") or 0),
                "cost_usd": float(row.get("cost_usd") or 0.0),
            }
            for row in model_rows
        ],
        "steps": timeline.get("steps") or [],
    }
    (HERE / "timeline_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    lines = [
        "# 计划 108 任务 7：PE02 每类用途调用读数（模型统一入口时间线）",
        "",
        f"- 任务：{summary['task_id']}",
        f"- 模型调用总次数：{total_calls}，合计 {total_seconds} 秒，费用 {total_cost} 美元",
        f"- 时间线墙钟：{summary['total_seconds']} 秒",
        "",
        "| 用途标签 | 次数 | 合计秒 | 失败次数 | 费用（美元） |",
        "|---|---|---|---|---|",
    ]
    for row in sorted(summary["by_purpose"], key=lambda r: r["purpose"]):
        lines.append(
            f"| `{row['purpose']}` | {row['calls']} | {row['total_seconds']} | {row['failures']} | {row['cost_usd']} |"
        )
    lines.append("")
    (HERE / "timeline_summary.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("model_calls", "model_seconds", "model_cost_usd")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
