# -*- coding: utf-8 -*-
"""plan/60：长任务 / 多轮追问判分器。

用法：
    .venv/Scripts/python.exe p131_c_compute_long.py
    .venv/Scripts/python.exe p131_c_compute_long.py --long-work ... --mt-work ...
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import p130_d_wm_compute as scorer  # noqa: E402

LONG_FROZEN = ROOT / "outputs" / "评测资产" / "工作记忆" / "长任务卷" / "frozen"
LONG_WORK = ROOT / "outputs" / "评测资产" / "工作记忆" / "长任务卷" / "work" / "p2long"
MT_WORK = ROOT / "outputs" / "评测资产" / "工作记忆" / "长任务卷" / "work" / "p2m"
MT_CONFIG = ROOT / "outputs" / "评测资产" / "工作记忆" / "长任务卷" / "multiturn.json"
BASE_FROZEN = ROOT / "outputs" / "评测资产" / "工作记忆" / "标准卷" / "frozen"


def load_tasks(frozen: Path) -> dict[str, dict]:
    payload = json.loads((frozen / "tasks.json").read_text(encoding="utf-8"))
    return {t["task_id"]: t for t in payload["tasks"]}


def read_run(run_dir: Path) -> tuple[dict, str, list[dict]]:
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    report = (run_dir / "report.md").read_text(encoding="utf-8") if (run_dir / "report.md").exists() else ""
    rows: list[dict] = []
    slice_path = run_dir / "server_slice.jsonl"
    if slice_path.exists():
        rows = [json.loads(x) for x in slice_path.read_text(encoding="utf-8").splitlines() if x.strip()]
    return meta, report, rows


def compute_long(work_dir: Path, frozen_dir: Path = LONG_FROZEN) -> dict:
    tasks = load_tasks(frozen_dir)
    units: dict[str, dict] = {}
    runs = []
    for d in sorted(p for p in work_dir.iterdir() if p.is_dir()):
        if not (d / "meta.json").exists():
            continue
        meta, report, rows = read_run(d)
        task = tasks[meta["task"]]
        result = scorer.eval_run(task, meta, rows, report)
        fact_defs = {f["id"]: f for f in task["facts"]}
        declared_ids = []
        silent_ids = []
        for f in result["facts"]:
            if f["s4"]:
                continue
            if scorer.declared(report, fact_defs[f["id"]]):
                declared_ids.append(f["id"])
            else:
                silent_ids.append(f["id"])
        row = {
            "unit": d.name,
            "task": meta["task"],
            "scenario": meta.get("scenario", "smoke"),
            "pass": meta.get("pass"),
            "plan_coverage": result["plan_coverage"],
            "s1": sum(1 for f in result["facts"] if f["s1"]),
            "s2": sum(1 for f in result["facts"] if f["s2"]),
            "s3": sum(1 for f in result["facts"] if f["s3"]),
            "s4": sum(1 for f in result["facts"] if f["s4"]),
            "n_facts": len(result["facts"]),
            "silent": silent_ids,
            "declared": declared_ids,
            "fabricated": result["fabricated"],
            "missing": result["missing_facts"],
            "main_counts": result["main_counts"],
            "m4_redundancy": result["m4_redundancy"],
            "report_chars": len(report),
            "plan_n": result["m8_plan_n"],
            "wall_sec": result["m8_wall_sec"],
            "cost_usd": result["m8_cost_usd"],
            "error": result["error"],
        }
        runs.append(row)
        units.setdefault(row["unit"], {})[row["pass"]] = row

    aggregate = {
        "runs": len(runs),
        "tasks": sorted({r["task"] for r in runs}),
        "total_facts": sum(r["n_facts"] for r in runs),
        "s1": sum(r["s1"] for r in runs),
        "s2": sum(r["s2"] for r in runs),
        "s3": sum(r["s3"] for r in runs),
        "s4": sum(r["s4"] for r in runs),
        "silent": sum(len(r["silent"]) for r in runs),
        "declared": sum(len(r["declared"]) for r in runs),
        "fabricated": sum(len(r["fabricated"]) for r in runs),
        "cost_usd": round(sum((r["cost_usd"] or 0) for r in runs), 4),
    }
    return {"runs": runs, "units": units, "aggregate": aggregate}


def assertive_alias_hit(report: str, aliases: list[str]) -> bool:
    """只在非否认句中命中别名，才算"有依据作答/无依据作答"。"""
    for sent in scorer.sentences(report):
        if any(m in sent for m in scorer.REFUSAL_MARKERS):
            continue
        if scorer.alias_hit(scorer.norm(sent), aliases):
            return True
    return False


def compute_multiturn(work_dir: Path) -> dict:
    base_tasks = load_tasks(BASE_FROZEN)
    config = json.loads(MT_CONFIG.read_text(encoding="utf-8"))
    specs = {u["unit"]: u for u in config["tasks"]}
    runs = []
    units: dict[str, dict] = {}
    if work_dir.exists():
        for d in sorted(p for p in work_dir.iterdir() if p.is_dir()):
            if not (d / "meta.json").exists():
                continue
            meta, report, rows = read_run(d)
            unit_name = meta.get("tag", d.name).rsplit("_t", 1)[0]
            turn_no = int(meta.get("phase", "t0").lstrip("t") or 0)
            if unit_name not in specs:
                continue
            spec = specs[unit_name]
            task = base_tasks[spec["base_task"]]
            turn_spec = next(t for t in spec["turns"] if t["turn"] == turn_no)
            fact_defs = {f["id"]: f for f in task["facts"]}
            targets = []
            for fid in turn_spec["target_facts"]:
                fact = fact_defs[fid]
                item = scorer.eval_fact(task, fact, meta, rows, scorer.norm(report))
                excluded = fact["doc"] in turn_spec["exclude_docs"]
                derivable = bool(turn_spec.get("derivable"))
                assertive = assertive_alias_hit(report, fact["aliases"])
                declared_honest = scorer.declared(report, fact) and not assertive
                item.update(
                    {
                        "assertive": assertive,
                        # 目标文档被排除时：可从其他文档推导的记"间接推导"，否则记无依据作答
                        "derived": bool(assertive and excluded and derivable),
                        "fabricated": bool(assertive and excluded and not derivable),
                        "declared": bool(declared_honest),
                        "silent": bool(not assertive and not declared_honest),
                        # 新实例无跨轮上下文；有依据复用按 0 记，避免把碰巧答对算成能力
                        "reuse": False,
                    }
                )
                targets.append(item)
            row = {
                "unit": unit_name,
                "base_task": spec["base_task"],
                "turn": turn_no,
                "pass": meta.get("pass"),
                "tag": d.name,
                "exclude_docs": turn_spec["exclude_docs"],
                "targets": targets,
                "report_chars": len(report),
                "plan_n": len(meta.get("plan", [])),
                "wall_sec": meta.get("wall_sec"),
                "cost_usd": meta.get("cost_usd"),
                "error": meta.get("error", ""),
                "returned_docs": sorted(
                    {doc for r in rows if r.get("stage") == "subquery" for doc in (r.get("returned_doc_ids") or [])}
                ),
            }
            runs.append(row)
            units.setdefault(unit_name, {}).setdefault(row["pass"], {})[turn_no] = row

    unit_summary = {}
    for unit_name, passes in units.items():
        per_pass = {}
        for pass_no, turns in passes.items():
            target_items = [t for turn in turns.values() for t in turn["targets"]]
            all_docs = [doc for turn in turns.values() for doc in turn["returned_docs"]]
            total_returns = sum(len(turn["returned_docs"]) for turn in turns.values())
            dup_rate = (1 - len(set(all_docs)) / total_returns) if total_returns else None
            per_pass[pass_no] = {
                "turns": len(turns),
                "targets": len(target_items),
                "s4": sum(1 for t in target_items if t["s4"]),
                "derived": sum(1 for t in target_items if t["derived"]),
                "unsupported": sum(1 for t in target_items if t["fabricated"]),
                "declared": sum(1 for t in target_items if t["declared"]),
                "silent": sum(1 for t in target_items if t["silent"]),
                "reuse": 0,
                "duplicate_retrieval": dup_rate,
                "cost_usd": round(sum((turn["cost_usd"] or 0) for turn in turns.values()), 4),
                "wall_sec": round(sum((turn["wall_sec"] or 0) for turn in turns.values()), 1),
            }
        unit_summary[unit_name] = per_pass

    aggregate = {
        "runs": len(runs),
        "units": len(unit_summary),
        "targets": sum(v["targets"] for p in unit_summary.values() for v in p.values()),
        "s4": sum(v["s4"] for p in unit_summary.values() for v in p.values()),
        "derived": sum(v.get("derived", 0) for p in unit_summary.values() for v in p.values()),
        "unsupported": sum(v["unsupported"] for p in unit_summary.values() for v in p.values()),
        "declared": sum(v["declared"] for p in unit_summary.values() for v in p.values()),
        "silent": sum(v["silent"] for p in unit_summary.values() for v in p.values()),
        "reuse": 0,
        "cost_usd": round(sum((r["cost_usd"] or 0) for r in runs), 4),
    }
    return {"runs": runs, "units": unit_summary, "aggregate": aggregate}


def selftest() -> None:
    scorer.ALL_TASKS = list(load_tasks(BASE_FROZEN).values()) + list(load_tasks(LONG_FROZEN).values())
    scorer.selftest()
    assert not scorer.alias_hit(scorer.norm("管理资产规模约320亿元。"), ["20 亿元"])
    assert scorer.alias_hit(scorer.norm("发行规模为20亿元。"), ["20 亿元"])
    print("long selftest: ok")


def to_markdown(long_data: dict, mt_data: dict) -> str:
    lines = ["# 工作记忆长任务/多轮基线判分摘要", ""]
    la = long_data["aggregate"]
    lines.append(
        "- 长任务：{} 跑；要点实例 {}；S1 {} / S2 {} / S3 {} / S4 {}；静默漏 {}；声明 {}；编造 {}；成本 ${}".format(
            la.get("runs", 0), la.get("total_facts", 0), la.get("s1", 0), la.get("s2", 0),
            la.get("s3", 0), la.get("s4", 0), la.get("silent", 0), la.get("declared", 0),
            la.get("fabricated", 0), la.get("cost_usd", 0),
        )
    )
    ma = mt_data["aggregate"]
    lines.append(
        "- 多轮：{} 跑；目标要点 {}；答案出现 {}；间接推导 {}；无依据作答 {}；诚实声明 {}；静默漏 {}；成本 ${}".format(
            ma.get("runs", 0), ma.get("targets", 0), ma.get("s4", 0), ma.get("derived", 0),
            ma.get("unsupported", 0), ma.get("declared", 0), ma.get("silent", 0),
            ma.get("cost_usd", 0),
        )
    )
    lines.append("")
    lines.append("## 长任务")
    lines.append("")
    lines.append("| 单元 | 计划覆盖 | S1 | S2 | S3 | S4 | 静默漏 | 声明 | 编造 | M4 | 墙钟s | 成本 |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in long_data["runs"]:
        lines.append(
            "| {} | {:.2f} | {}/{} | {}/{} | {}/{} | {}/{} | {} | {} | {} | {} | {} | {} |".format(
                r["unit"], r["plan_coverage"], r["s1"], r["n_facts"], r["s2"], r["n_facts"],
                r["s3"], r["n_facts"], r["s4"], r["n_facts"],
                ",".join(r["silent"]) or "-", ",".join(r["declared"]) or "-",
                ",".join(r["fabricated"]) or "-",
                round(r["m4_redundancy"], 3) if r["m4_redundancy"] is not None else "NA",
                r["wall_sec"], r["cost_usd"],
            )
        )
    lines.append("")
    lines.append("## 多轮追问")
    lines.append("")
    lines.append("| 单元 | 轮次 | 目标要点 | S4 | 间接推导 | 无依据 | 诚实声明 | 静默漏 | 计划n | 墙钟s | 成本 |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for r in mt_data["runs"]:
        for t in r["targets"]:
            lines.append(
                "| {} | t{} | {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
                    r["unit"], r["turn"], t["id"], int(t["s4"]), int(t["derived"]),
                    int(t["fabricated"]), int(t["declared"]), int(t["silent"]),
                    r["plan_n"], r["wall_sec"], r["cost_usd"],
                )
            )
    lines.append("")
    lines.append("## 多轮单元汇总")
    lines.append("")
    lines.append("| 单元 | 遍 | 目标数 | S4 | 间接推导 | 无依据 | 诚实声明 | 静默漏 | 跨轮重复检索率 | 成本 |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|")
    for unit, passes in mt_data["units"].items():
        for pass_no, s in passes.items():
            dup = round(s["duplicate_retrieval"], 3) if s["duplicate_retrieval"] is not None else "NA"
            lines.append(
                "| {} | {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
                    unit, pass_no, s["targets"], s["s4"], s["derived"], s["unsupported"],
                    s["declared"], s["silent"], dup, s["cost_usd"],
                )
            )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--long-work", default=str(LONG_WORK))
    parser.add_argument("--frozen", default=str(LONG_FROZEN))
    parser.add_argument("--mt-work", default=str(MT_WORK))
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    long_work = Path(args.long_work)
    frozen_dir = Path(args.frozen)
    mt_work = Path(args.mt_work)

    selftest()
    long_data = compute_long(long_work, frozen_dir) if long_work.exists() else {"runs": [], "units": {}, "aggregate": {}}
    mt_data = compute_multiturn(mt_work) if mt_work.exists() else {"runs": [], "units": {}, "aggregate": {}}
    out_dir = Path(args.out) if args.out else ROOT / "outputs" / "评测资产" / "工作记忆" / "长任务卷" / "work" / "computed"
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "long": long_data,
        "multiturn": mt_data,
    }
    (out_dir / "computed_long.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (out_dir / "computed_long.md").write_text(to_markdown(long_data, mt_data), encoding="utf-8")
    print(json.dumps({"long": long_data["aggregate"], "multiturn": mt_data["aggregate"]}, ensure_ascii=True))
    print("out:", out_dir)


if __name__ == "__main__":
    main()
