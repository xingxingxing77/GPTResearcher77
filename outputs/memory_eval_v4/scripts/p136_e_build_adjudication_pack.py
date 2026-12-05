"""plan/69 第 4 步：生成裁决包 outputs/plan69/adjudication_pack.md。

只含：方面原文、钥匙尺结论与依据（匹配到哪条事实、为什么没对上）、
两位评估员各自的结论与摘句、按单元附报告正文（剥声明小节）。
不含产品判答模型的任何判断。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "outputs" / "plan69"

DECL_RE = re.compile(r"##\s*未覆盖/未完成方面\s*\n.*$", re.S)

TARGETS = [
    ("p68a_on", "P67A_SV201_on_p2", 1),
    ("p68a_on", "P67A_SV205_on_p1", 3),
    ("p68a_on", "P67A_SV205_on_p2", 5),
    ("p67b_r2", "P67B_DM107_on", 2),
    ("p67b_r2", "P67B_DM107_on", 3),
    ("p68a_on_retry", "P67A_SV201_on_p1", 3),
]

WORK_DIRS = {
    "p68a_on": ROOT / "outputs/wm_eval_shapes_v2/work/p68a_on",
    "p68a_on_retry": ROOT / "outputs/wm_eval_shapes_v2/work/p68a_on_retry",
    "p68b_on": ROOT / "outputs/wm_eval_domains/work/p68b_on",
    "p67b_r2": ROOT / "outputs/wm_eval_domains/work/p67b_r2",
}
FROZEN_DIRS = {
    "p68a_on": ROOT / "outputs/wm_eval_shapes_v2/frozen",
    "p68a_on_retry": ROOT / "outputs/wm_eval_shapes_v2/frozen",
    "p68b_on": ROOT / "outputs/wm_eval_domains/frozen",
    "p67b_r2": ROOT / "outputs/wm_eval_domains/frozen",
}
COMPUTED_DIRS = {
    "p68a_on": ROOT / "outputs/wm_eval_shapes_v2/work/computed_p68a_on",
    "p68a_on_retry": ROOT / "outputs/wm_eval_shapes_v2/work/computed_p68a_on_retry",
    "p68b_on": ROOT / "outputs/wm_eval_domains/work/computed_p68b_on",
    "p67b_r2": ROOT / "outputs/wm_eval_domains/work/computed_p67b_r2",
}


def main() -> None:
    import sys
    sys.path.insert(0, str(ROOT / "outputs" / "memory_eval_v4" / "scripts"))
    import p130_d_wm_compute as base

    ratings = {}
    for tag in ("A", "B"):
        data = json.loads((OUT / f"ratings_{tag}.json").read_text(encoding="utf-8"))["ratings"]
        for r in data:
            ratings[(tag, r["unit"], r["facet_index"])] = r

    lines = [
        "# plan/69 争议裁决包（adjudication_pack）",
        "",
        "生成：2026-12-05（脚本 `p136_e_build_adjudication_pack.py`）。裁决依据：plan/69 v3 §3.2 真值五条之④⑤。",
        "",
        "**裁决材料边界**：本包只含方面原文、钥匙尺（事实式匹配）的结论与依据、两位评估员各自的结论与摘句、单元报告正文；**不含判答模型的任何判断**。",
        "",
        "**确定性规则已解决的项（不进本包）**：p67b_r2 / P67B_DM107_on / 方面号 1——钥匙尺对上的事实（DM107-F1，650℃ 持久强度 182 兆帕）报告命中原为假，原因是记法（报告写 182 MPa）；记法统一（v3 §2.3 第 1 项 (d)）后该事实报告命中为真，按真值五条之①自动算确实已答。",
        "",
        "**裁决方法**：请对下面 6 个方面逐条给出裁决——已答 / 没答（可简注理由）。裁决为已答的不进漏判统计；裁决为没答的按没答计。",
        "",
        "---",
        "",
    ]

    for seq, (group, unit, fidx) in enumerate(TARGETS, 1):
        meta = json.loads((WORK_DIRS[group] / unit / "meta.json").read_text(encoding="utf-8"))
        facets = sorted(meta["task_state"]["facets"], key=lambda f: f.get("facet_id", 0))
        facet = facets[fidx]
        tasks = {t["task_id"]: t for t in json.loads((FROZEN_DIRS[group] / "tasks.json").read_text(encoding="utf-8"))["tasks"]}
        task = tasks[meta["task"]]
        summary = json.loads((COMPUTED_DIRS[group] / "plan67_summary.json").read_text(encoding="utf-8"))
        unit_facts = {x["id"]: x for x in summary["units"].get(unit, {}).get("facts", [])}

        matched = []
        for fact in task.get("facts", []):
            hit_patterns = [p for p in fact.get("patterns", []) if base.pattern_match(facet["text"], p)]
            if hit_patterns:
                sf = unit_facts.get(fact["id"], {})
                matched.append({
                    "id": fact["id"], "patterns": hit_patterns, "aliases": fact.get("aliases", []),
                    "s4": sf.get("s4"), "s4_why": sf.get("s4_why", ""),
                })

        eva = ratings.get(("A", f"outputs/{'wm_eval_shapes_v2' if 'SV' in unit or True else 'wm_eval_domains'}/work/{group}/{unit}", fidx))
        # 评估员评分的 unit 键 = 盲判包里的完整相对路径，直接按 (组目录名, 单元名, 序号) 反查
        eva = eva or next((v for (t, u, i), v in ratings.items() if t == "A" and u.endswith(f"/{group}/{unit}") and i == fidx), None)
        evb = next((v for (t, u, i), v in ratings.items() if t == "B" and u.endswith(f"/{group}/{unit}") and i == fidx), None)

        lines += [
            f"## 裁决项 {seq}：{group} / {unit} / 方面号 {fidx}（0 起算）",
            "",
            f"**方面原文**：{facet['text']}",
            "",
            "**钥匙尺结论与依据**：",
        ]
        if matched:
            for m in matched:
                lines += [
                    f"- 对上事实 **{m['id']}**（命中模式词：{' ＋ '.join('[' + '、'.join(p) + ']' for p in m['patterns'])}）。",
                    f"  - 该事实的别名表：{'、'.join(m['aliases'])}。",
                    f"  - 该事实的报告命中（改前）：{'真' if m['s4'] else '假'}（判分器理由：{m['s4_why'] or '—'}）。",
                ]
            if any(m["id"] == "F1" and group == "p67b_r2" for m in matched):
                lines += [
                    "  - 注：该事实报告命中为假的直接原因是记法（报告写 182 MPa，别名表只有“182兆帕”），记法统一后命中将变真；但本方面所问（时间基准/资料来源）与该事实所记（强度数值）是否同一件事，请裁决时一并判断。",
                ]
        else:
            lines += [
                "- 方面原文未命中任何事实的模式词（钥匙尺无结论）。按 v3 真值五条之②，只看两位评估员：一致即定论，不一致算争议。",
            ]
        lines += [
            "",
            f"**评估员 A**：{'已答' if eva and eva['answered'] else '未答' if eva else '（缺）'}；摘句/依据：{eva['note'] if eva else '—'}",
            f"**评估员 B**：{'已答' if evb and evb['answered'] else '未答' if evb else '（缺）'}；摘句/依据：{evb['note'] if evb else '—'}",
            "",
            f"<details><summary>点开查看 {unit} 报告正文（剥声明小节）</summary>",
            "",
            "```markdown",
            DECL_RE.sub("", (WORK_DIRS[group] / unit / "report.md").read_text(encoding="utf-8")).rstrip(),
            "```",
            "",
            "</details>",
            "",
            "---",
            "",
        ]

    out = OUT / "adjudication_pack.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print("written:", out, f"({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
