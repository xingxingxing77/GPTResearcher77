# -*- coding: utf-8 -*-
"""plan/83 基线读数：对号结果 + 单元健康度 + 声明条数 + 性能。

用法：
    .venv/Scripts/python.exe p127_c_compute.py \
        --work outputs/plan83/evidence_127/work --out-root p81_v5_plan83glm --prefix P81V5PLAN83GLM \
        --rater-a outputs/plan83/evidence_127/mapping/baseline_rater_a.json \
        --rater-b outputs/plan83/evidence_127/mapping/baseline_rater_b.json \
        --out outputs/plan83/evidence_127/acceptance_v5_baseline.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5" / "frozen"


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", required=True)
    parser.add_argument("--out-root", required=True)
    parser.add_argument("--prefix", required=True)
    parser.add_argument("--rater-a", required=True)
    parser.add_argument("--rater-b", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    tasks_doc = read_json(FROZEN / "tasks.json")
    tasks = tasks_doc if isinstance(tasks_doc, list) else tasks_doc.get("tasks", tasks_doc)
    sub_ids = [[s.get("id") or s.get("subq_id") for s in t.get("sub_questions", [])] for t in tasks]

    work = Path(args.work)
    unit_rows, facet_texts = [], {}
    for task in [f"PE{i:02d}" for i in range(1, 13)]:
        meta = read_json(work / args.out_root / f"{args.prefix}_{task}_on" / "meta.json")
        state = meta.get("task_state") or {}
        facets = state.get("facets") or []
        facet_texts[task] = [f.get("text") for f in facets]
        guard_path = work / f"runner_guard_{args.prefix}_{task}_on.json"
        guard = read_json(guard_path) if guard_path.is_file() else {}
        report_path = work / args.out_root / f"{args.prefix}_{task}_on" / "report.md"
        report_text = report_path.read_text(encoding="utf-8") if report_path.is_file() else ""
        decl = {"fully_unknown": 0, "unconfirmed": 0, "missing": 0, "other": 0, "lines": 0}
        if "## 未覆盖/未完成方面" in report_text:
            section = report_text.split("## 未覆盖/未完成方面", 1)[1]
            for raw in section.splitlines():
                line = raw.strip()
                if not line.startswith("- "):
                    continue
                decl["lines"] += 1
                if "未能确认报告是否回答" in line:
                    decl["fully_unknown"] += 1
                elif "公开资料尚未确认" in line:
                    decl["unconfirmed"] += 1
                elif "报告未回答" in line:
                    decl["missing"] += 1
                else:
                    decl["other"] += 1
        answer_status = {}
        for f in facets:
            answer_status[f.get("answer_status")] = answer_status.get(f.get("answer_status"), 0) + 1
        unit_rows.append({
            "task_id": task,
            "declarations": decl,
            "answer_status_counts": answer_status,
            "answer_coverage_source": state.get("answer_coverage_source"),
            "answer_coverage_error": state.get("answer_coverage_error"),
            "error": meta.get("error", ""),
            "report_chars": meta.get("report_chars", 0),
            "wall_sec": meta.get("wall_sec"),
            "cost_usd": meta.get("cost_usd"),
            "plan_coverage_source": state.get("plan_coverage_source"),
            "facet_count": len(facets),
            "dropped_facets": state.get("dropped_facets"),
            "backfill_reasons": state.get("backfill_reasons"),
            "guard_calls": len(guard.get("provider_records") or []),
            "guard_all_models_match": guard.get("all_models_match"),
            "guard_models": sorted({m for r in (guard.get("provider_records") or []) for m in (r.get("models_returned") or [])}),
            "date": meta.get("date"),
        })

    a = {x["subq_id"]: x["facet_indexes"] for x in read_json(Path(args.rater_a))["mappings"]}
    b = {x["subq_id"]: x["facet_indexes"] for x in read_json(Path(args.rater_b))["mappings"]}
    all_ids = [sid for group in sub_ids for sid in group]
    if set(a) != set(all_ids) or set(b) != set(all_ids):
        raise SystemExit("对号输出与标准小问清单对不上")
    conclusion_mismatch = [sid for sid in all_ids if bool(a[sid]) != bool(b[sid])]
    consensus = {sid: sorted(set(a[sid]) | set(b[sid])) for sid in all_ids}
    mapped = [sid for sid in all_ids if consensus[sid]]
    unmapped = [sid for sid in all_ids if not consensus[sid]]

    walls = sorted(r["wall_sec"] for r in unit_rows if r["wall_sec"])
    costs = [r["cost_usd"] for r in unit_rows if r["cost_usd"] is not None]
    summary = {
        "step": "plan83_v5_glm_baseline",
        "model": "glm-5.3-flash",
        "head": __import__("subprocess").run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
        "units": len(unit_rows),
        "sub_questions": len(all_ids),
        "plan_coverage": {"mapped": len(mapped), "denominator": len(all_ids), "unmapped": unmapped},
        "mapping": {"rater_conclusion_mismatch": conclusion_mismatch,
                    "exact_index_agreement": sum(1 for s in all_ids if a[s] == b[s])},
        "health": {
            "errors": sum(1 for r in unit_rows if r["error"]),
            "empty_reports": sum(1 for r in unit_rows if not r["report_chars"]),
            "fallback_units": sum(1 for r in unit_rows if r["plan_coverage_source"] != "llm"),
            "dropped_facets_total": sum(int(r["dropped_facets"] or 0) for r in unit_rows),
            "guard_calls_total": sum(r["guard_calls"] for r in unit_rows),
            "guard_models": sorted({m for r in unit_rows for m in r["guard_models"]}),
            "answer_coverage_fallback_units": sum(1 for r in unit_rows if r["answer_coverage_source"] != "llm"),
            "answer_coverage_errors": [r["task_id"] for r in unit_rows if r["answer_coverage_error"]],
            "guard_all_match": all(r["guard_all_models_match"] for r in unit_rows),
        },
        "performance": {
            "wall_sec_median": walls[len(walls) // 2] if walls else None,
            "wall_sec_max": walls[-1] if walls else None,
        },
        "cost_usd": round(sum(costs), 6),
        "unit_rows": unit_rows,
        "mapped_sub_questions": mapped,
        "declarations_total": {
            "fully_unknown": sum(r["declarations"]["fully_unknown"] for r in unit_rows),
            "unconfirmed": sum(r["declarations"]["unconfirmed"] for r in unit_rows),
            "missing": sum(r["declarations"]["missing"] for r in unit_rows),
            "other": sum(r["declarations"]["other"] for r in unit_rows),
            "lines": sum(r["declarations"]["lines"] for r in unit_rows),
        },
        "answer_status_total": {
            k: sum(r["answer_status_counts"].get(k, 0) for r in unit_rows)
            for k in ("answered", "missing", "unknown")
        },
        "cost_note": "unit_rows 合计是 12 个终版单元的花费；另有 PE06/PE12 第一次超时补跑前花费 0.5237，整批合计 5.3651。",
        "mapping_detail": {sid: {"rater_a": a[sid], "rater_b": b[sid], "consensus": consensus[sid]} for sid in all_ids},
    }
    out = Path(args.out)
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("plan_coverage", "health", "cost_usd")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
