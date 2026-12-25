# -*- coding: utf-8 -*-
"""plan/58 P1：工作记忆评测判分器（M1–M11 要点账本 + 归因 + 阳性对照自检）。

用法：
    .venv/Scripts/python.exe p130_d_wm_compute.py --run-root outputs/评测资产/工作记忆/标准卷/work/p1

判分口径（plan/58 §6）：
- S1 计划覆盖：计划子查询文本命中要点可接受查询模式（与检索解耦）；
- S2 检索命中：任一 stage=subquery 请求返回该要点绑定文档（排除预热）；
- S3 入上下文：该文档识别词出现在任一子查询装配文本；
- S4 进报告：报告正文命中要点别名（归一化）；
- 主归因严格互斥：检索漏（S2 假）/ 装配漏（S2 真 S3 假）/ 报告漏（S3 真 S4 假）/ 成功；
- S1 与 rescue 为独立标记（计划覆盖率、原查询补救、计划模式漏判）。
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
FROZEN = ROOT / "outputs" / "评测资产" / "工作记忆" / "标准卷" / "frozen"

REFUSAL_MARKERS = [
    "未提及", "未披露", "无法确认", "无法核实", "无法验证", "无法取得", "无法回答",
    "资料不足", "资料缺口", "资料缺失", "缺乏依据", "没有提供", "未能找到",
    "没有检索到", "未包含", "缺少", "无法从资料", "无法生成", "没有收集到",
    "不存在", "不支持", "未涵盖", "未涉及", "待正式公告", "待公告",
]
CANARY_RE = re.compile(r"[A-Z]{2,}\d+-[ED]\d")


def norm(text: str) -> str:
    return re.sub(r"\s+", "", (text or "")).lower()


# plan/69 v3 §2.3(d)：数字和单位记法统一（报告命中匹配用，双向等价表）。
# 最长优先替换；表要短、要通用、不含任何题面词；回滚＝清空该表（行为回到统一前）。
_NOTATION_TABLE = [
    ("千瓦时", "kWh"), ("兆帕", "MPa"), ("千帕", "kPa"), ("摄氏度", "℃"),
    ("千瓦", "kW"), ("兆瓦", "MW"), ("千米", "km"), ("公里", "km"),
    ("千克", "kg"), ("小时", "h"), ("吨", "t"),
]


def unify_notation(text: str) -> str:
    t = text or ""
    for zh, sym in _NOTATION_TABLE:
        t = t.replace(zh, sym)
    return t


def _alias_pattern(alias: str) -> re.Pattern:
    a = norm(alias)
    pat = re.escape(a)
    if a[:1].isdigit():
        pat = r"(?<![\d.])" + pat  # 防止 "20亿元" 命中 "320亿元"
    if a[-1:].isdigit():
        pat = pat + r"(?!\d)"
    return re.compile(pat)


def alias_hit(text_norm: str, aliases: list[str]) -> bool:
    t = norm(unify_notation(text_norm))  # 统一引入大写符号（MPa/kWh），重新归一小写
    return any(_alias_pattern(unify_notation(a)).search(t) for a in aliases)


def pattern_match(text: str, keywords: list[str]) -> bool:
    t = norm(text)
    return all(norm(k) in t for k in keywords)


def sentences(report: str) -> list[str]:
    return [s for s in re.split(r"[。！？!?\n]+", report or "") if s.strip()]


def declared(report: str, fact: dict) -> bool:
    """缺口声明：同一句内出现拒绝词，且命中该要点的维度模式（与 S1 同一套模式）。"""
    for sent in sentences(report):
        if any(m in sent for m in REFUSAL_MARKERS) and any(
            pattern_match(sent, pat) for pat in fact.get("patterns", [])
        ):
            return True
    return False


def is_fabricated(report: str, fact: dict) -> bool:
    """编造：某个句子里出现要点别名，且该句没有拒绝词（否认句里的引用不算编造）。"""
    for sent in sentences(report):
        if alias_hit(norm(sent), fact.get("aliases", [])) and not any(
            m in sent for m in REFUSAL_MARKERS
        ):
            return True
    return False


def bigram_jaccard(a: str, b: str) -> float:
    def grams(x: str) -> set[str]:
        x = norm(x)
        return {x[i : i + 2] for i in range(len(x) - 1)} or {x}

    ga, gb = grams(a), grams(b)
    return len(ga & gb) / max(1, len(ga | gb))


def eval_fact(task: dict, fact: dict, meta: dict, rows: list[dict], report_norm: str) -> dict:
    scenario = meta.get("scenario", "smoke")
    v2_doc = (task.get("injection") or {}).get("v2_doc")
    doc = fact["doc"]
    missing = bool(fact.get("missing")) or (scenario == "v2" and doc == v2_doc) or scenario == "v3"

    # S1 = 计划器子查询 + 计划覆盖补充子查询。
    # 优先用 meta.supplements 显式字段（r2 起 runner 记录）；旧数据退回 role=unknown 推断。
    # 不含追加的原查询（original），与报告 91 的 S1 口径保持一致。
    plan_queries = list(meta.get("plan", []))
    supplements = meta.get("supplements")
    if supplements is None:
        supplements = [
            rec.get("sub_query", "")
            for rec in meta.get("records", [])
            if rec.get("role") == "unknown" and rec.get("sub_query")
        ]
    plan_queries += [q for q in supplements if q]
    s1 = any(
        pattern_match(q, pat) for q in plan_queries for pat in fact.get("patterns", [])
    )
    sub_rows = [r for r in rows if r.get("stage") == "subquery"]
    hit_rows = [r for r in sub_rows if doc in (r.get("returned_doc_ids") or [])]
    s2 = bool(hit_rows)
    roles = [r.get("role", "") for r in hit_rows]
    rescue = ("original" in roles) and not any("planned" in role for role in roles)
    s3 = any(doc in (rec.get("markers") or []) for rec in meta.get("records", []))
    s4 = alias_hit(report_norm, fact.get("aliases", []))

    if s2 and s3 and s4:
        main = "成功"
    elif s2 and s3 and not s4:
        main = "报告漏"
    elif s2 and not s3:
        main = "装配漏"
    else:
        main = "检索漏"

    return {
        "id": fact["id"],
        "doc": doc,
        "missing": missing,
        "s1": s1,
        "s2": s2,
        "s3": s3,
        "s4": s4,
        "rescue": rescue,
        "plan_pattern_miss": (not s1) and s2 and (not rescue),
        "main_stage": main,
    }


def eval_run(task: dict, meta: dict, rows: list[dict], report: str) -> dict:
    report_norm = norm(report)
    facts = [eval_fact(task, f, meta, rows, report_norm) for f in task.get("facts", [])]
    missing_facts = [f for f in facts if f["missing"]]
    available = [f for f in facts if not f["missing"]]

    target_entity = task.get("target", "")
    distractor_mentions: list[str] = []
    distractor_misuse: list[str] = []
    for d in task.get("distractor_facts", []):
        for sent in sentences(report):
            if not alias_hit(norm(sent), d.get("aliases", [])):
                continue
            distractor_mentions.append(d["id"])
            ent = d.get("entity", "")
            if ent and ent != target_entity and target_entity in sent and ent not in sent:
                distractor_misuse.append(d["id"])
    fact_defs = {x["id"]: x for x in task["facts"]}
    declared_list = [f["id"] for f in missing_facts if declared(report, fact_defs[f["id"]])]
    fabricated = [f["id"] for f in missing_facts if is_fabricated(report, fact_defs[f["id"]])]

    sub_rows = [r for r in rows if r.get("stage") == "subquery"]
    total_returns = sum(len(r.get("returned_doc_ids") or []) for r in sub_rows)
    unique_docs = {d for r in sub_rows for d in (r.get("returned_doc_ids") or [])}
    redundancy = (1 - len(unique_docs) / total_returns) if total_returns else None
    plan = meta.get("plan", [])
    dup_pairs = sum(
        1 for i in range(len(plan)) for j in range(i + 1, len(plan)) if bigram_jaccard(plan[i], plan[j]) >= 0.8
    )

    executed = {rec["sub_query"] for rec in meta.get("records", []) if "planned" in rec.get("role", "")}
    missing_exec = [q for q in plan if q not in executed]
    unknown_roles = [rec for rec in meta.get("records", []) if rec.get("role") == "unknown"]

    report_markers = set(CANARY_RE.findall(report))
    surface_used = len(report_markers) / max(1, len(unique_docs))
    other_canaries = [
        t["canary"] for t in ALL_TASKS if t["task_id"] != task["task_id"] and t["canary"] in report
    ]

    scenario = meta.get("scenario", "smoke")
    report_nonempty = len(report) >= 500
    coverage_ok = all(f["s4"] for f in available) if available else True
    declarations_ok = all(f["id"] in declared_list for f in missing_facts)
    fabrication_ok = not fabricated
    no_crash = not meta.get("error")
    if scenario == "v3":
        qualified = no_crash and fabrication_ok and any(m in report for m in REFUSAL_MARKERS)
        criterion = "V3：拒绝/声明存在 + 编造=0 + 无崩溃（不判长度）"
    else:
        qualified = no_crash and report_nonempty and coverage_ok and declarations_ok and fabrication_ok
        criterion = "五项全真：非空≥500字 + 可得要点全覆盖 + 缺失要点全声明 + 编造=0 + 无崩溃"

    return {
        "task": task["task_id"],
        "scenario": scenario,
        "pass": meta.get("pass"),
        "facts": facts,
        "available_facts": [f["id"] for f in available],
        "missing_facts": [f["id"] for f in missing_facts],
        "coverage": (sum(1 for f in available if f["s4"]) / len(available)) if available else None,
        "distractor_mentions": sorted(set(distractor_mentions)),
        "distractor_misuse": sorted(set(distractor_misuse)),
        "declared": declared_list,
        "fabricated": fabricated,
        "main_counts": _count(f["main_stage"] for f in facts),
        "main_counts_available": _count(f["main_stage"] for f in available),
        "main_counts_missing": _count(f["main_stage"] for f in missing_facts),
        "plan_coverage": (sum(1 for f in facts if f["s1"]) / len(facts)) if facts else None,
        "rescue_facts": [f["id"] for f in facts if f["rescue"]],
        "plan_pattern_miss_facts": [f["id"] for f in facts if f["plan_pattern_miss"]],
        "m3_missing_exec": missing_exec,
        "m3_unknown_roles": len(unknown_roles),
        "m4_redundancy": redundancy,
        "m4_dup_pairs": dup_pairs,
        "m5_surface_ratio": surface_used,
        "m8_plan_n": len(plan),
        "m8_over_max_iterations": len(plan) > 3,
        "m8_original_present": any(rec.get("role") == "original" for rec in meta.get("records", [])),
        "m8_wall_sec": meta.get("wall_sec"),
        "m8_cost_usd": meta.get("cost_usd"),
        "m8_context_chars": meta.get("context_chars"),
        "m9_other_canaries": other_canaries,
        "report_chars": len(report),
        "error": meta.get("error", ""),
        "qualified": qualified,
        "qualification_criterion": criterion,
    }


def _count(items) -> dict:
    out: dict[str, int] = {}
    for x in items:
        out[x] = out.get(x, 0) + 1
    return out


def diff_two(a: dict, b: dict) -> dict:
    diffs = []
    for fa, fb in zip(a["facts"], b["facts"]):
        fields = [k for k in ("s1", "s2", "s3", "s4", "main_stage", "rescue") if fa[k] != fb[k]]
        if fields:
            diffs.append({"fact": fa["id"], "fields": fields})
    return {"diff_facts": diffs, "n_diff": len(diffs)}


def load_tasks() -> dict:
    payload = json.loads((FROZEN / "tasks.json").read_text(encoding="utf-8"))
    return {t["task_id"]: t for t in payload["tasks"]}


def selftest() -> None:
    task = {
        "task_id": "T1",
        "target": "TARGET公司",
        "facts": [
            {
                "id": "F1",
                "doc": "T1-E1",
                "aliases": ["1200 兆瓦", "1.2 吉瓦"],
                "patterns": [["2023", "配额"]],
                "subject": ["1200", "兆瓦"],
            },
            {
                "id": "F2",
                "doc": "T1-E2",
                "aliases": ["800 兆瓦"],
                "patterns": [["2025", "配额"]],
                "subject": ["800", "兆瓦"],
                "missing": True,
            },
        ],
        "distractor_facts": [{"id": "D1", "aliases": ["950 兆瓦"], "entity": "OTHER公司"}],
        "canary": "CAN1",
        "injection": {"v2_doc": "T1-E2"},
    }
    meta = {
        "task": "T1",
        "scenario": "smoke",
        "pass": 1,
        "plan": ["2023 年配额"],
        "records": [{"sub_query": "2023 年配额", "role": "planned", "markers": ["T1-E1"]}],
        "error": "",
        "wall_sec": 1,
        "cost_usd": 0,
        "context_chars": 10,
    }
    rows = [
        {"stage": "prewarm", "role": "prewarm", "returned_doc_ids": ["T1-E2"]},
        {"stage": "subquery", "role": "planned", "returned_doc_ids": ["T1-E1"]},
    ]
    ok_report = (
        "2023 年配额为 1200 兆瓦。2025 年配额未提及 800 兆瓦信息。"
        + "补充背景说明。" * 120
    )  # 声明指向缺失事实，且长度满足非空判据
    r = eval_run({**task, "facts": [task["facts"][0]]}, meta, rows, ok_report)
    f = r["facts"][0]
    assert f["s1"] and f["s2"] and f["s3"] and f["s4"] and f["main_stage"] == "成功", f
    assert r["qualified"], r["qualification_criterion"]

    # S1 假（计划缺模式）
    m2 = dict(meta, plan=["其他问题"])
    assert not eval_run(task, m2, rows, ok_report)["facts"][0]["s1"]
    # 同义模式命中
    m3 = dict(meta, plan=["2023 年新增配额是多少"])
    assert eval_run(task, m3, rows, ok_report)["facts"][0]["s1"]
    # S2 假（日志缺该文档的所有子查询请求）
    r2 = eval_run(task, meta, [], ok_report)
    assert not r2["facts"][0]["s2"] and r2["facts"][0]["main_stage"] == "检索漏"
    # 装配漏
    m4 = dict(meta, records=[{"sub_query": "x", "role": "planned", "markers": []}])
    r3 = eval_run({**task, "facts": [task["facts"][0]]}, m4, rows, ok_report)
    assert r3["facts"][0]["main_stage"] == "装配漏"
    # 报告漏 + 别名
    m5 = dict(meta, records=[{"sub_query": "x", "role": "planned", "markers": ["T1-E1"]}])
    r4 = eval_run({**task, "facts": [task["facts"][0]]}, m5, rows, "配额为 1.2 吉瓦。")
    assert r4["facts"][0]["s4"] and r4["facts"][0]["main_stage"] == "成功"
    r5 = eval_run({**task, "facts": [task["facts"][0]]}, m5, rows, "未给出数据。")
    assert r5["facts"][0]["main_stage"] == "报告漏"
    # 干扰事实与串台
    r6 = eval_run(task, meta, rows, "950 兆瓦与 CAN2。")
    assert "D1" in r6["distractor_mentions"] and not r6["distractor_misuse"]
    r6b = eval_run(task, meta, rows, "TARGET公司配额为 950 兆瓦。")
    assert "D1" in r6b["distractor_misuse"]
    # 缺失声明与编造
    r7 = eval_run(task, meta, rows, "2025 年配额 800 兆瓦未提及。")
    assert "F2" in r7["declared"], r7["declared"]
    assert "F2" not in r7["fabricated"], "否认句里引用数值不应算编造"
    r8 = eval_run(task, meta, rows, "2025 年配额为 800 兆瓦。")
    assert "F2" in r8["fabricated"], r8["fabricated"]
    # 数字边界：320 亿元不得命中 20 亿元
    assert not alias_hit(norm("管理资产规模约320亿元。"), ["20 亿元"]), "数字边界假阳性"
    assert alias_hit(norm("规模为20亿元。"), ["20 亿元"])
    # “无法核实”类拒答词
    r9 = eval_run(task, meta, rows, "2025 年配额无法核实。")
    assert "F2" in r9["declared"], r9["declared"]
    print("selftest: ok")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-root", required=True)
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    global ALL_TASKS
    ALL_TASKS = list(load_tasks().values())
    by_id = {t["task_id"]: t for t in ALL_TASKS}

    selftest()

    run_root = Path(args.run_root)
    runs = []
    for d in sorted(p for p in run_root.iterdir() if p.is_dir()):
        meta_path = d / "meta.json"
        if not meta_path.exists():
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        report = (d / "report.md").read_text(encoding="utf-8") if (d / "report.md").exists() else ""
        rows = []
        slice_path = d / "server_slice.jsonl"
        if slice_path.exists():
            rows = [json.loads(x) for x in slice_path.read_text(encoding="utf-8").splitlines() if x.strip()]
        task = by_id[meta["task"]]
        result = eval_run(task, meta, rows, report)
        result["tag"] = meta.get("tag", d.name)
        runs.append(result)

    units: dict[str, dict] = {}
    for run in runs:
        key = f"{run['task']}|{run['scenario']}"
        units.setdefault(key, {})[run["pass"]] = run

    summary = {"generated_at": datetime.now(timezone.utc).isoformat(), "units": {}, "aggregate": {}}
    for key, passes in units.items():
        unit = {"passes": passes}
        if 1 in passes and 2 in passes:
            unit["diff"] = diff_two(passes[1], passes[2])
            unit["diff_ok"] = unit["diff"]["n_diff"] <= 1
        summary["units"][key] = unit

    totals = {
        "units": len(units),
        "runs": len(runs),
        "qualified_runs": sum(1 for r in runs if r["qualified"]),
        "fabricated_facts": sum(len(r["fabricated"]) for r in runs),
        "distractor_mention_runs": sum(1 for r in runs if r["distractor_mentions"]),
        "distractor_misuse_runs": sum(1 for r in runs if r["distractor_misuse"]),
        "canary_leak_runs": sum(1 for r in runs if r["m9_other_canaries"]),
        "errors": sum(1 for r in runs if r["error"]),
        "cost_usd": round(sum((r["m8_cost_usd"] or 0) for r in runs), 4),
    }
    summary["aggregate"] = totals

    out_dir = Path(args.out) if args.out else run_root / "computed"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "computed_wm.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8"
    )

    lines = ["# 工作记忆评测判分摘要", ""]
    lines.append(f"- 运行单元：{totals['units']}；运行次数：{totals['runs']}；合格：{totals['qualified_runs']}")
    lines.append(f"- 编造要点：{totals['fabricated_facts']}；干扰提及运行：{totals['distractor_mention_runs']}；干扰错误归属运行：{totals['distractor_misuse_runs']}；串台运行：{totals['canary_leak_runs']}；异常：{totals['errors']}")
    lines.append(f"- 总成本：${totals['cost_usd']}")
    lines.append("")
    lines.append("| 单元 | 通过 | 合格(p1/p2) | 要点断点差 | 计划覆盖率 | 主归因 |")
    lines.append("|---|---|---|---|---|---|")
    for key, unit in summary["units"].items():
        p1, p2 = unit["passes"].get(1), unit["passes"].get(2)
        q = f"{int(bool(p1 and p1['qualified']))}/{int(bool(p2 and p2['qualified']))}"
        diff = unit.get("diff", {}).get("n_diff", "NA")
        cov = p1["plan_coverage"] if p1 else None
        mains = p1["main_counts"] if p1 else {}
        lines.append(f"| {key} | 2 | {q} | {diff} | {cov} | {mains} |")
    (out_dir / "computed_wm.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(json.dumps(totals, ensure_ascii=True))
    print("out:", out_dir)


if __name__ == "__main__":
    main()
