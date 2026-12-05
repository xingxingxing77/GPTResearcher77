"""plan/69 第 5 步：记法统一重判变化表。

对比升级前后五组 computed/plan67_summary.json，列出每一个报告命中（s4）及
派生字段发生变化的事实（改前、改后、原因＝命中的别名与记法对）。
输出 outputs/plan69/notation_rescore_diff.json 并打印汇总。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "outputs" / "memory_eval_v4" / "scripts"))
import p130_d_wm_compute as base  # noqa: E402

PAIRS = [
    ("outputs/wm_eval_shapes_v2/work/computed_p67a_r2", "outputs/wm_eval_shapes_v2/work/computed_p67a_r2_n2"),
    ("outputs/wm_eval_domains/work/computed_p67b_r2", "outputs/wm_eval_domains/work/computed_p67b_r2_n2"),
    ("outputs/wm_eval_shapes_v2/work/computed_p68a_on", "outputs/wm_eval_shapes_v2/work/computed_p68a_on_n2"),
    ("outputs/wm_eval_shapes_v2/work/computed_p68a_on_retry", "outputs/wm_eval_shapes_v2/work/computed_p68a_on_retry_n2"),
    ("outputs/wm_eval_domains/work/computed_p68b_on", "outputs/wm_eval_domains/work/computed_p68b_on_n2"),
]
FROZEN_DIRS = {
    "outputs/wm_eval_shapes_v2/work/computed_p67a_r2": ROOT / "outputs/wm_eval_shapes_v2/frozen",
    "outputs/wm_eval_domains/work/computed_p67b_r2": ROOT / "outputs/wm_eval_domains/frozen",
    "outputs/wm_eval_shapes_v2/work/computed_p68a_on": ROOT / "outputs/wm_eval_shapes_v2/frozen",
    "outputs/wm_eval_shapes_v2/work/computed_p68a_on_retry": ROOT / "outputs/wm_eval_shapes_v2/frozen",
    "outputs/wm_eval_domains/work/computed_p68b_on": ROOT / "outputs/wm_eval_domains/frozen",
}
WATCH = ("s4", "s4_why", "stage", "wrong_context", "fabricated", "parametric_leak")


def fired_pair(alias: str) -> str:
    """该别名里触发了哪条记法对（用于变化原因栏）。"""
    u = base.unify_notation(alias)
    for zh, sym in base._NOTATION_TABLE:
        if zh in alias and zh not in u:
            return f"{zh}→{sym}"
    return ""


def main() -> None:
    changes = []
    for old_dir, new_dir in PAIRS:
        old = json.loads((ROOT / old_dir / "plan67_summary.json").read_text(encoding="utf-8"))
        new = json.loads((ROOT / new_dir / "plan67_summary.json").read_text(encoding="utf-8"))
        tasks = {t["task_id"]: t for t in json.loads(
            (FROZEN_DIRS[old_dir] / "tasks.json").read_text(encoding="utf-8"))["tasks"]}
        assert set(old["units"]) == set(new["units"]), old_dir
        for unit in sorted(old["units"]):
            of, nf = old["units"][unit]["facts"], new["units"][unit]["facts"]
            assert [f["id"] for f in of] == [f["id"] for f in nf], unit
            task = tasks[old["units"][unit]["task"]]
            fdefs = {f["id"]: f for f in task.get("facts", [])}
            for a, b in zip(of, nf):
                diff = {k: (a.get(k), b.get(k)) for k in WATCH if a.get(k) != b.get(k)}
                if not diff:
                    continue
                fired = ""
                for alias in fdefs[a["id"]].get("aliases", []):
                    pair = fired_pair(alias)
                    if pair:
                        fired = f"别名『{alias}』触发 {pair}"
                        break
                changes.append({
                    "group": Path(old_dir).name, "unit": unit, "fact": a["id"],
                    "alias_note": fdefs[a["id"]].get("aliases", []),
                    "reason": fired or "记法统一（具体别名见 alias_note）",
                    "diff": diff,
                })
    out = ROOT / "outputs/plan69/notation_rescore_diff.json"
    out.write_text(json.dumps({"pairs": PAIRS, "changes": changes}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"changed_facts": len(changes)}, ensure_ascii=False))
    for c in changes:
        print(f"- {c['group']} / {c['unit']} / {c['fact']}: " +
              "；".join(f"{k} {v[0]}→{v[1]}" for k, v in c["diff"].items()) +
              f" ｜ {c['reason']}")


if __name__ == "__main__":
    main()
