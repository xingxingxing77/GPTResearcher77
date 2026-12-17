# -*- coding: utf-8 -*-
"""plan/100 多轮端到端结果的确定性检查（不调用模型）。

读取 baseline/ 与 after/ 两次运行产物，检查：
- 两次运行都完成 3 单元 × 3 轮、报告与快照保存、目标事实与复用来源；
- after 新增判据：唯一复用来源 ≤3、每个来源只渲染 1 次、复用记录含唯一来源
  与去重计数、覆盖子查询 0 次检索请求、重复来源块为 0、检索总数不高于 baseline、
  总费用 ≤8 美元。
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXPECTATIONS = json.loads((HERE / "expectations.json").read_text(encoding="utf-8"))
LABELS = ("baseline", "after")
REF_LINE_RE = re.compile(r"^\s*\[(\d+)\]\s*(.*?)\s+-\s+(https?://\S+)\s*$")


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", (text or "")).lower()


def _alias_hit(report: str, aliases: list[str]) -> str:
    normalized = _norm(report)
    for alias in aliases:
        if _norm(alias) and _norm(alias) in normalized:
            return alias
    return ""


def _reference_blocks(report: str) -> list[dict]:
    blocks = []
    for line in report.splitlines():
        match = REF_LINE_RE.match(line)
        if match:
            blocks.append(
                {
                    "index": match.group(1),
                    "title": match.group(2).strip(),
                    "url": match.group(3).strip(),
                }
            )
    return blocks


def _duplicate_reference_blocks(report: str) -> dict:
    blocks = _reference_blocks(report)
    url_counts: dict[str, int] = {}
    pair_counts: dict[tuple[str, str], int] = {}
    for block in blocks:
        url_counts[block["url"]] = url_counts.get(block["url"], 0) + 1
        key = (block["url"], block["title"])
        pair_counts[key] = pair_counts.get(key, 0) + 1
    duplicate_urls = [
        {"url": url, "count": count} for url, count in url_counts.items() if count > 1
    ]
    duplicate_pairs = [
        {"url": url, "title": title, "count": count}
        for (url, title), count in pair_counts.items()
        if count > 1
    ]
    return {
        "reference_count": len(blocks),
        "unique_url_count": len(url_counts),
        "duplicate_urls": duplicate_urls,
        "duplicate_title_url_pairs": duplicate_pairs,
    }


def _evaluate_run(label: str, label_dir: Path) -> dict:
    summary_path = label_dir / "multiturn_summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.is_file() else {}
    by_unit = {row["unit"]: row for row in summary.get("units") or []}
    checks: list[dict] = []
    target_rows: list[dict] = []
    retrieval_total = int(summary.get("total_retrieval_requests") or 0)
    total_cost = float(summary.get("total_cost_usd") or 0.0)
    if not summary:
        checks.append({"label": label, "check": "summary_present", "pass": False})
        return {
            "label": label,
            "summary": summary,
            "checks": checks,
            "target_rows": target_rows,
            "retrieval_total": retrieval_total,
            "total_cost": total_cost,
        }

    for unit_id, unit_exp in EXPECTATIONS["units"].items():
        unit_row = by_unit.get(unit_id) or {}
        turns = {int(item["turn"]): item for item in unit_row.get("turns") or []}
        checks.append(
            {
                "label": label,
                "unit": unit_id,
                "check": "all_three_turns_saved",
                "pass": set(turns.keys()) == {1, 2, 3},
            }
        )
        for turn_no in (1, 2, 3):
            meta_path = label_dir / f"{unit_id}_t{turn_no}_meta.json"
            meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
            checks.append(
                {
                    "label": label,
                    "unit": unit_id,
                    "turn": turn_no,
                    "check": "turn_report_ok",
                    "pass": bool(meta.get("report_chars")) and meta.get("errors") == 0,
                    "meta": {
                        k: meta.get(k)
                        for k in (
                            "wall_sec",
                            "report_chars",
                            "costs_usd",
                            "errors",
                            "retrieval_requests",
                        )
                    },
                }
            )
            snap_path = label_dir / f"{unit_id}_t{turn_no}_snapshot.json"
            snapshot = json.loads(snap_path.read_text(encoding="utf-8")) if snap_path.is_file() else None
            prev_research_id = f"plan100-{label}-{unit_id}-t{turn_no - 1}"
            checks.append(
                {
                    "label": label,
                    "unit": unit_id,
                    "turn": turn_no,
                    "check": "snapshot_saved_with_session",
                    "pass": bool(snapshot)
                    and snapshot.get("session_id") == unit_id
                    and (
                        turn_no == 1
                        or snapshot.get("parent_research_id") == prev_research_id
                    ),
                }
            )
            if turn_no == 1:
                continue
            spec = unit_exp["turns"][str(turn_no)]
            report_path = label_dir / f"{unit_id}_t{turn_no}_report.md"
            report = report_path.read_text(encoding="utf-8") if report_path.is_file() else ""
            hit_alias = _alias_hit(report, spec["expected_aliases"])
            target_row = {
                "label": label,
                "unit": unit_id,
                "turn": turn_no,
                "target_facts": spec["target_facts"],
                "target_docs": spec["target_docs"],
                "derivable": spec.get("derivable", False),
                "alias_hit": hit_alias,
                "present": bool(hit_alias),
            }
            target_rows.append(target_row)
            checks.append(
                {
                    "label": label,
                    "unit": unit_id,
                    "turn": turn_no,
                    "check": "target_fact_present",
                    "pass": bool(hit_alias),
                    "details": target_row,
                }
            )
            reuse = (snapshot or {}).get("reuse") or {}
            reused_items = reuse.get("reused") or []
            reused_urls = [str(item.get("url") or "") for item in reused_items]
            target_reused = all(
                any(url.endswith(f"/{doc}") for url in reused_urls)
                for doc in spec["target_docs"]
            )
            checks.append(
                {
                    "label": label,
                    "unit": unit_id,
                    "turn": turn_no,
                    "check": "target_evidence_reused_from_previous",
                    "pass": bool(reused_items)
                    and reuse.get("source_research_id") == prev_research_id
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
                    "label": label,
                    "unit": unit_id,
                    "turn": turn_no,
                    "check": "reuse_skipped_retrieval",
                    "pass": int(reuse.get("skipped_retrieval_count") or 0) >= 1,
                }
            )
            saved_at = str(
                (snapshot or {}).get("saved_at")
                or (meta.get("snapshot_reuse") or {}).get("source_saved_at")
                or ""
            )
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
                    "label": label,
                    "unit": unit_id,
                    "turn": turn_no,
                    "check": "report_marks_reuse_and_date",
                    "pass": has_marker and has_date,
                    "details": {"has_marker": has_marker, "has_date": has_date, "dates": date_forms},
                }
            )

            if label == "after":
                _plan100_checks(checks, unit_id, turn_no, spec, meta, snapshot or {}, reuse, report)

    return {
        "label": label,
        "summary": summary,
        "checks": checks,
        "target_rows": target_rows,
        "retrieval_total": retrieval_total,
        "total_cost": total_cost,
    }


def _plan100_checks(
    checks: list[dict],
    unit_id: str,
    turn_no: int,
    spec: dict,
    meta: dict,
    snapshot: dict,
    reuse: dict,
    report: str,
) -> None:
    reused_items = reuse.get("reused") or []
    unique_sources = reuse.get("unique_sources") or []
    unique_count = int(reuse.get("unique_source_count") or 0)
    deduped_count = int(reuse.get("deduped_count") or 0)
    rendered_true = [item for item in reused_items if item.get("rendered") is True]
    rendered_false = [item for item in reused_items if item.get("rendered") is False]
    rendered_by_source: dict[tuple[str, str], int] = {}
    for item in rendered_true:
        key = (str(item.get("url") or ""), str(item.get("old_citation_id")))
        rendered_by_source[key] = rendered_by_source.get(key, 0) + 1
    duplicate_context_blocks = [
        {"url": key[0], "old_citation_id": key[1], "rendered_count": count}
        for key, count in rendered_by_source.items()
        if count > 1
    ]
    unique_ids = {str(item.get("old_citation_id")) for item in unique_sources}
    rendered_ids = {str(item.get("old_citation_id")) for item in rendered_true}
    unique_identities = {
        (str(item.get("url") or ""), str(item.get("old_citation_id")))
        for item in unique_sources
    }
    checks.append(
        {
            "label": "after",
            "unit": unit_id,
            "turn": turn_no,
            "check": "unique_reused_sources_cap",
            "pass": unique_count <= 3
            and len(unique_sources) == unique_count
            and len(unique_identities) == unique_count,
            "details": {
                "unique_source_count": unique_count,
                "unique_sources_len": len(unique_sources),
                "unique_source_ids": sorted(unique_ids),
                "records": len(reused_items),
                "rendered_true": len(rendered_true),
                "rendered_false": len(rendered_false),
                "deduped_count": deduped_count,
            },
        }
    )
    checks.append(
        {
            "label": "after",
            "unit": unit_id,
            "turn": turn_no,
            "check": "unique_source_rendered_once",
            "pass": len(rendered_true) == unique_count
            and len(rendered_by_source) == unique_count
            and not duplicate_context_blocks
            and unique_ids == rendered_ids,
            "details": {
                "duplicate_context_blocks": duplicate_context_blocks,
                "rendered_ids": sorted(rendered_ids),
                "unique_ids": sorted(unique_ids),
            },
        }
    )
    reuse_evidence_urls = [
        str(item.get("url") or "") for item in (snapshot.get("reuse_evidence") or [])
    ]
    unique_urls = {str(item.get("url") or "") for item in unique_sources}
    checks.append(
        {
            "label": "after",
            "unit": unit_id,
            "turn": turn_no,
            "check": "dedupe_count_consistent",
            "pass": deduped_count == len(rendered_false)
            and len(reused_items) == unique_count + deduped_count
            and unique_urls.issubset(set(reuse_evidence_urls)),
            "details": {
                "records": len(reused_items),
                "unique_count": unique_count,
                "deduped_count": deduped_count,
                "rendered_false": len(rendered_false),
                "reuse_evidence_len": len(reuse_evidence_urls),
            },
        }
    )
    ref_dups = _duplicate_reference_blocks(report)
    checks.append(
        {
            "label": "after",
            "unit": unit_id,
            "turn": turn_no,
            "check": "report_duplicate_source_blocks_zero",
            "pass": not ref_dups["duplicate_urls"]
            and not ref_dups["duplicate_title_url_pairs"]
            and not duplicate_context_blocks,
            "details": ref_dups,
        }
    )
    covered_queries = {
        str(item.get("query") or "")
        for item in reused_items
        if item.get("query")
    }
    retrieval_queries = [str(q or "") for q in (meta.get("retrieval_queries") or [])]
    original_query = str(spec.get("query") or "")
    covered_retrieved = sorted(
        query
        for query in covered_queries
        if query and query != original_query and query in retrieval_queries
    )
    planning_only = all(query == original_query for query in retrieval_queries)
    checks.append(
        {
            "label": "after",
            "unit": unit_id,
            "turn": turn_no,
            "check": "covered_subqueries_no_retrieval",
            "pass": not covered_retrieved
            and planning_only
            and len(retrieval_queries) <= 1
            and int(reuse.get("skipped_retrieval_count") or 0) == len(covered_queries),
            "details": {
                "covered_queries": sorted(covered_queries),
                "retrieval_queries": retrieval_queries,
                "original_query": original_query,
                "planning_warmup_only": planning_only,
                "skipped_retrieval_count": reuse.get("skipped_retrieval_count"),
                "covered_retrieved": covered_retrieved,
                "note": "plan_research 在生成子查询前固定用原始查询做一次首检索器预热（计划 94 同口径），不计作被覆盖子查询的检索；其余被覆盖子查询文本不得出现在本轮检索日志中",
            },
        }
    )
    checks.append(
        {
            "label": "after",
            "unit": unit_id,
            "turn": turn_no,
            "check": "honest_reuse_provenance",
            "pass": reuse.get("source_research_id")
            == f"plan100-after-{unit_id}-t{turn_no - 1}"
            and all(
                str(item.get("url") or "").startswith("http://127.0.0.1:")
                for item in reused_items
            )
            and bool(spec.get("target_docs")),
            "details": {"source_research_id": reuse.get("source_research_id")},
        }
    )


def main() -> int:
    evaluations = {}
    for label in LABELS:
        label_dir = HERE / label
        if not (label_dir / "multiturn_summary.json").is_file():
            print(f"ERROR: missing {label}/multiturn_summary.json")
            return 1
        evaluations[label] = _evaluate_run(label, label_dir)

    after = evaluations["after"]
    baseline = evaluations["baseline"]
    checks: list[dict] = []
    checks.extend(baseline["checks"])
    checks.extend(after["checks"])

    # 目标事实：after 6/6（记忆必需 5/5、可推导 1/1），且不低于 baseline
    after_targets = after["target_rows"]
    baseline_targets = baseline["target_rows"]
    after_passed = sum(1 for row in after_targets if row["present"])
    baseline_passed = sum(1 for row in baseline_targets if row["present"])
    non_derivable = [row for row in after_targets if not row["derivable"]]
    derivable = [row for row in after_targets if row["derivable"]]
    non_derivable_passed = sum(1 for row in non_derivable if row["present"])
    checks.append(
        {
            "check": "after_target_facts_6_of_6_not_lower_than_baseline",
            "pass": after_passed == len(after_targets) == 6
            and non_derivable_passed == len(non_derivable) == 5
            and sum(1 for row in derivable if row["present"]) == len(derivable) == 1
            and after_passed >= baseline_passed,
            "details": {
                "after_passed": after_passed,
                "after_total": len(after_targets),
                "baseline_passed": baseline_passed,
                "baseline_total": len(baseline_targets),
                "memory_necessary_passed": non_derivable_passed,
                "memory_necessary_total": len(non_derivable),
                "derivable_passed": sum(1 for row in derivable if row["present"]),
                "derivable_total": len(derivable),
            },
        }
    )
    checks.append(
        {
            "check": "retrieval_requests_not_increased",
            "pass": after["retrieval_total"] <= baseline["retrieval_total"],
            "details": {
                "after_total": after["retrieval_total"],
                "baseline_total": baseline["retrieval_total"],
            },
        }
    )
    checks.append(
        {
            "check": "cost_within_8_usd",
            "pass": after["total_cost"] <= 8.0,
            "details": {
                "after_cost_usd": after["total_cost"],
                "baseline_cost_usd": baseline["total_cost"],
            },
        }
    )

    failed = [row for row in checks if not row.get("pass")]
    result = {
        "total": len(checks),
        "passed": len(checks) - len(failed),
        "failed": failed,
        "all_pass": not failed,
        "target_instances": {
            "baseline": baseline_targets,
            "after": after_targets,
        },
        "retrieval": {
            "baseline_total": baseline["retrieval_total"],
            "after_total": after["retrieval_total"],
        },
        "cost_usd": {
            "baseline_total": baseline["total_cost"],
            "after_total": after["total_cost"],
        },
        "checks": checks,
    }
    (HERE / "verify_result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "total": result["total"],
                "passed": result["passed"],
                "all_pass": result["all_pass"],
                "failed": failed,
                "retrieval": result["retrieval"],
                "cost_usd": result["cost_usd"],
                "targets_after": [
                    {k: row.get(k) for k in ("unit", "turn", "present", "alias_hit")}
                    for row in after_targets
                ],
            },
            ensure_ascii=False,
            indent=1,
        )
    )
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
