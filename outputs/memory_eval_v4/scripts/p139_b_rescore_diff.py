# -*- coding: utf-8 -*-
"""plan/69 §2.3(1) 自检：判分器升级前后对旧数据重判，逐项比对（不调模型）。

用法：
    .venv/Scripts/python.exe p139_b_rescore_diff.py --before <改前根> --after <改后根> \
        --groups p67a_r2=outputs/wm_eval_shapes_v2/work/p67a_r2,...

每组目录下应有 plan67_runs.json（p134_a 的输出）。--groups 给出 组名=运行根 目录，
运行根的上两级目录里应有 frozen/（考卷），脚本据此读事实别名做自动归因。
脚本读题面与报告，主代理不读；输出只含事实编号与字段变化，不含题面、别名原文或报告正文。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import p134_a_compute_plan67 as scorer  # noqa: E402

FACT_FIELDS = [
    "s1", "s2", "s3", "s4", "s4_why", "declared", "stage",
    "wrong_context", "fabricated", "parametric_leak",
]
RUN_FIELDS = [
    "s1", "s2", "s3", "s4", "n", "silent_counts", "honest_miss", "wrong_context",
    "fabricated", "parametric_leak", "declaration_count", "true_declaration",
    "false_declaration", "declaration_precision", "missing_aspects", "answered_aspects",
    "mixed_aspects", "declared_aspects", "declared_missing_aspects",
    "false_declared_aspects", "mixed_declared_aspects", "aspect_declaration_coverage",
    "aspect_declaration_precision", "mechanism_silent_rate",
]
# plan/70 D2：账本记账的旧键（plan/69 口径）逐项比对；plan/70 新增键不进本表
ANSWER_COV_FIELDS = [
    "facets", "declared", "truth_answered", "truth_missed", "truth_disputed",
    "declared_true", "silent_miss", "unknown_facets", "false_declared",
    "disputed_declared", "disputed_undeclared", "source", "measured",
]


def _alias_in(text: str, aliases: list[str]) -> bool:
    return bool(text) and any(
        scorer.base.alias_hit(scorer.norm(s), aliases) for s in scorer.base.sentences(text)
    )


def classify(report: str, fact_def: dict, before: dict, after: dict) -> str:
    """给一条发生变化的事实自动归因（只看结构，不输出原文）。"""
    aliases = fact_def.get("aliases", [])
    in_section = _alias_in(scorer.declaration_section(report), aliases)
    in_body = _alias_in(scorer.report_body(report), aliases)
    if before["s4"] and not after["s4"]:
        if in_section and not in_body:
            return "答案别名只出现在声明小节，升级前被当成报告命中"
        return "正文含别名却未命中，需人工看" if in_body else "声明小节与正文都未见别名，需人工看"
    if not before["s4"] and after["s4"]:
        return "升级后才命中"
    if before["declared"] != after["declared"]:
        return "声明判定变化"
    return "其他"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--before", required=True)
    ap.add_argument("--after", required=True)
    ap.add_argument("--groups", required=True, help="组名=运行根目录,逗号分隔")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    groups: dict[str, Path] = {}
    for item in args.groups.split(","):
        name, _, work = item.partition("=")
        path = Path(work.strip())
        groups[name.strip()] = path if path.is_absolute() else ROOT / path

    result: dict = {"groups": {}, "changed_facts": [], "changed_runs": [], "total_facts": 0, "total_runs": 0}
    for name, work in groups.items():
        tasks = {
            t["task_id"]: t
            for t in json.loads((work.parent.parent / "frozen" / "tasks.json").read_text(encoding="utf-8"))["tasks"]
        }
        before = json.loads((Path(args.before) / name / "plan67_runs.json").read_text(encoding="utf-8"))
        after = json.loads((Path(args.after) / name / "plan67_runs.json").read_text(encoding="utf-8"))
        bm = {r["unit"]: r for r in before}
        am = {r["unit"]: r for r in after}
        assert set(bm) == set(am), f"{name}: 改前改后单元集合不一致"
        g = {"runs": len(bm), "facts": 0, "changed_facts": 0, "changed_runs": 0}
        for unit in bm:
            rb, ra = bm[unit], am[unit]
            assert len(rb["facts"]) == len(ra["facts"]), unit
            g["facts"] += len(rb["facts"])
            task = tasks[rb["task"]]
            defs = {f["id"]: f for f in task["facts"]}
            report_path = work / unit / "report.md"
            report = report_path.read_text(encoding="utf-8") if report_path.exists() else ""
            for fb, fa in zip(rb["facts"], ra["facts"]):
                diff = {k: [fb[k], fa[k]] for k in FACT_FIELDS if fb[k] != fa[k]}
                if diff:
                    g["changed_facts"] += 1
                    result["changed_facts"].append({
                        "group": name, "unit": unit, "fact": fb["id"], "fields": diff,
                        "reason": classify(report, defs[fb["id"]], fb, fa),
                    })
            rdiff = {k: [rb.get(k), ra.get(k)] for k in RUN_FIELDS if rb.get(k) != ra.get(k)}
            # plan/70 D2：answer_coverage 的旧键逐项比对（双方都存在时）
            ab, aa = rb.get("answer_coverage"), ra.get("answer_coverage")
            acov_diff = {}
            if isinstance(ab, dict) and isinstance(aa, dict):
                acov_diff = {k: [ab.get(k), aa.get(k)] for k in ANSWER_COV_FIELDS if ab.get(k) != aa.get(k)}
            if rdiff or acov_diff:
                g["changed_runs"] += 1
                result["changed_runs"].append({"group": name, "unit": unit, "fields": rdiff,
                                               "answer_coverage_fields": acov_diff})
        result["groups"][name] = g
        result["total_facts"] += g["facts"]
        result["total_runs"] += g["runs"]

    out = Path(args.out) if args.out else Path(args.after).parent / "rescore_diff.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k not in ("changed_facts", "changed_runs")},
                     ensure_ascii=False, indent=1))
    print(f"变化的事实 {len(result['changed_facts'])} 条；读数变化的跑 {len(result['changed_runs'])} 个")
    for c in result["changed_facts"]:
        print(f"  [{c['group']}] {c['unit']} {c['fact']}: {json.dumps(c['fields'], ensure_ascii=False)} | {c['reason']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
