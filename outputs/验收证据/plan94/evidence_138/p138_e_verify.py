# -*- coding: utf-8 -*-
"""plan/94 多轮端到端结果的确定性检查（不调用模型）。"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
EXPECTATIONS = json.loads((HERE / "expectations.json").read_text(encoding="utf-8"))


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", (text or "")).lower()


def _alias_hit(report: str, aliases: list[str]) -> str:
    normalized = _norm(report)
    for alias in aliases:
        if _norm(alias) and _norm(alias) in normalized:
            return alias
    return ""


def _baseline_retrieval_counts() -> dict[str, list[int]]:
    result = {}
    base = ROOT / "outputs" / "wm_eval_long" / "work" / "p2m"
    for unit in ("MT001", "MT002", "MT003"):
        counts = []
        for turn in ("t1", "t2", "t3"):
            for p in ("p1", "p2"):
                path = base / f"{unit}_{turn}_{p}" / "server_slice.jsonl"
                if path.is_file():
                    counts.append(
                        len([line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()])
                    )
        result[unit] = counts
    return result


def main() -> int:
    summary = json.loads((HERE / "multiturn_summary.json").read_text(encoding="utf-8"))
    by_unit = {row["unit"]: row for row in summary["units"]}
    baseline = _baseline_retrieval_counts()
    baseline_per_turn = 5  # 报告 91 存档每个单元/轮次均为 5 次检索请求（含预热）

    checks: list[dict] = []
    target_rows: list[dict] = []
    retrieval_new_total = 0
    retrieval_old_total = 0

    for unit_id, unit_exp in EXPECTATIONS["units"].items():
        unit_row = by_unit.get(unit_id) or {}
        turns = {int(item["turn"]): item for item in unit_row.get("turns") or []}
        checks.append(
            {
                "unit": unit_id,
                "check": "all_three_turns_saved",
                "pass": set(turns.keys()) == {1, 2, 3},
            }
        )
        for turn_no in (1, 2, 3):
            meta_path = HERE / f"{unit_id}_t{turn_no}_meta.json"
            meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
            checks.append(
                {
                    "unit": unit_id,
                    "turn": turn_no,
                    "check": "turn_report_ok",
                    "pass": bool(meta.get("report_chars")) and meta.get("errors") == 0,
                    "meta": {k: meta.get(k) for k in ("wall_sec", "report_chars", "costs_usd", "errors", "retrieval_requests")},
                }
            )
            retrieval_new_total += int(meta.get("retrieval_requests") or 0)
            retrieval_old_total += baseline_per_turn
            snap_path = HERE / f"{unit_id}_t{turn_no}_snapshot.json"
            snapshot = json.loads(snap_path.read_text(encoding="utf-8")) if snap_path.is_file() else None
            checks.append(
                {
                    "unit": unit_id,
                    "turn": turn_no,
                    "check": "snapshot_saved_with_session",
                    "pass": bool(snapshot)
                    and snapshot.get("session_id") == unit_id
                    and (turn_no == 1 or snapshot.get("parent_research_id") == f"plan94-{unit_id}-t{turn_no - 1}"),
                }
            )
            if turn_no == 1:
                continue
            spec = unit_exp["turns"][str(turn_no)]
            report_path = HERE / f"{unit_id}_t{turn_no}_report.md"
            report = report_path.read_text(encoding="utf-8") if report_path.is_file() else ""
            hit_alias = _alias_hit(report, spec["expected_aliases"])
            target_rows.append(
                {
                    "unit": unit_id,
                    "turn": turn_no,
                    "target_facts": spec["target_facts"],
                    "target_docs": spec["target_docs"],
                    "derivable": spec.get("derivable", False),
                    "alias_hit": hit_alias,
                    "present": bool(hit_alias),
                }
            )
            checks.append(
                {
                    "unit": unit_id,
                    "turn": turn_no,
                    "check": "target_fact_present",
                    "pass": bool(hit_alias),
                    "details": target_rows[-1],
                }
            )
            reuse = (snapshot or {}).get("reuse") or {}
            reused_items = reuse.get("reused") or []
            reused_urls = [str(item.get("url") or "") for item in reused_items]
            target_reused = all(
                any(url.endswith(f"/{doc}") for url in reused_urls) for doc in spec["target_docs"]
            )
            checks.append(
                {
                    "unit": unit_id,
                    "turn": turn_no,
                    "check": "target_evidence_reused_from_previous",
                    "pass": bool(reused_items)
                    and reuse.get("source_research_id") == f"plan94-{unit_id}-t{turn_no - 1}"
                    and target_reused,
                    "details": {
                        "reuse_enabled": reuse.get("enabled"),
                        "source_research_id": reuse.get("source_research_id"),
                        "reused_count": len(reused_urls),
                        "target_reused": target_reused,
                        "skipped_retrieval_count": reuse.get("skipped_retrieval_count"),
                        "unmatched_subqueries": reuse.get("unmatched_subqueries"),
                        "conflicts": reuse.get("conflicts"),
                        "reused_urls": reused_urls,
                    },
                }
            )
            checks.append(
                {
                    "unit": unit_id,
                    "turn": turn_no,
                    "check": "reuse_skipped_retrieval",
                    "pass": int(reuse.get("skipped_retrieval_count") or 0) >= 1,
                }
            )
            saved_at = str((snapshot or {}).get("saved_at") or (meta.get("snapshot_reuse") or {}).get("source_saved_at") or "")
            date_part = saved_at[:10]
            date_forms = []
            if date_part:
                date_forms.append(date_part)
                try:
                    dt = datetime.fromisoformat(date_part)
                    date_forms.append(f"{dt.year}年{dt.month}月{dt.day}日")
                    date_forms.append(f"{dt.year} 年 {dt.month} 月 {dt.day} 日")
                except Exception:
                    pass
            has_marker = ("上一轮" in report) or ("复用" in report)
            has_date = any(form and form in report for form in date_forms) if date_forms else False
            checks.append(
                {
                    "unit": unit_id,
                    "turn": turn_no,
                    "check": "report_marks_reuse_and_date",
                    "pass": has_marker and has_date,
                    "details": {"has_marker": has_marker, "has_date": has_date, "dates": date_forms},
                }
            )

    checks.append(
        {
            "check": "retrieval_requests_drop_at_least_20pct",
            "pass": retrieval_new_total <= retrieval_old_total * 0.8,
            "details": {
                "new_total": retrieval_new_total,
                "baseline_total": retrieval_old_total,
                "drop_pct": round((1 - retrieval_new_total / retrieval_old_total) * 100, 1) if retrieval_old_total else 0,
                "baseline_per_unit_counts_from_archive": baseline,
            },
        }
    )
    # 目标实例：6 个里 5 个不可推导（MT002 第 2 次查询可推导单列）
    non_derivable = [row for row in target_rows if not row["derivable"]]
    derivable = [row for row in target_rows if row["derivable"]]
    memory_necessary_passed = sum(1 for row in non_derivable if row["present"])
    checks.append(
        {
            "check": "memory_necessary_targets_at_least_4_of_5",
            "pass": memory_necessary_passed >= 4,
            "details": {
                "non_derivable_passed": memory_necessary_passed,
                "non_derivable_total": len(non_derivable),
                "derivable_passed": sum(1 for row in derivable if row["present"]),
                "derivable_total": len(derivable),
            },
        }
    )

    failed = [row for row in checks if not row.get("pass")]
    result = {
        "total": len(checks),
        "passed": len(checks) - len(failed),
        "failed": failed,
        "all_pass": not failed,
        "target_instances": target_rows,
        "checks": checks,
    }
    (HERE / "verify_result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({"total": result["total"], "passed": result["passed"], "all_pass": result["all_pass"], "failed": failed, "targets": target_rows}, ensure_ascii=False, indent=1))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
