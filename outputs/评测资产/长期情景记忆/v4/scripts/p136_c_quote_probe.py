"""plan/69 §3.1 诊断补采：对漏判案例所在单元重跑判答，打印模型摘录原句。

只读、只补采、不写产品文件；输出到 stdout 供人工核对。
用法：python p136_b_quote_probe.py
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT / "outputs" / "评测资产" / "长期情景记忆" / "v4" / "scripts"))
import p136_a_plan69_replay as P  # noqa: E402

TARGETS = {"g0:P67A_SV201_on_p2", "g0:P67A_SV205_on_p1", "g0:P67A_SV205_on_p2", "g3:P67B_DM107_on"}
GROUP_DIRS = {
    "g0": ROOT / "outputs/评测资产/工作记忆/形状卷/v2/work/p68a_on",
    "g1": ROOT / "outputs/评测资产/工作记忆/形状卷/v2/work/p68a_on_retry",
    "g2": ROOT / "outputs/评测资产/工作记忆/领域卷/work/p68b_on",
    "g3": ROOT / "outputs/评测资产/工作记忆/领域卷/work/p67b_r2",
}


async def main_async() -> None:
    rep = json.loads((ROOT / "outputs/验收证据/plan69/replay_r1/replay_rows.json").read_text(encoding="utf-8"))
    truths = rep["truths"]
    for r in rep["results"]:
        u = r["unit"]
        if u not in TARGETS:
            continue
        g, name = u.split(":", 1)
        d = GROUP_DIRS[g] / name
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        facets = sorted(meta["task_state"]["facets"], key=lambda f: f.get("facet_id", 0))
        report_body = P.strip_declaration((d / "report.md").read_text(encoding="utf-8"))
        res = await P.judge_one(u, truths[u]["query"], facets, report_body)
        print("=" * 90)
        print(u, f"{res.get('seconds')}s")
        for row, truth in zip(res["rows"], truths[u]["facets"]):
            if truth["truth_i"] == "missed":
                print(f"  [漏判案例] 方面{row['facet_index']}: {truth['text']}")
                print(f"    模型判答={row['answered']} 原句在报告中={row['quote_ok']}")
                print(f"    原句: {row.get('quote','')[:220]}")
                facts = truth["matched_facts"]
                print(f"    匹配事实: {facts}")


def main() -> None:
    P.load_env()
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
