# -*- coding: utf-8 -*-
"""plan/61 P0：工作记忆状态机/证据台账验收审计。

用法：
    .venv/Scripts/python.exe p132_a_p0_state_audit.py \
        --root outputs/评测资产/工作记忆/长任务卷/work/p0long \
        --root outputs/评测资产/工作记忆/长任务卷/work/p0mt
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
OUT = ROOT / "outputs" / "评测资产" / "工作记忆" / "长任务卷" / "work" / "computed_p0"


def audit_root(root: Path) -> list[dict]:
    rows = []
    if not root.exists():
        return rows
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        meta_path = d / "meta.json"
        if not meta_path.exists():
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        state = meta.get("task_state")
        row = {
            "tag": d.name,
            "task": meta.get("task"),
            "phase": meta.get("phase", ""),
            "pass": meta.get("pass"),
            "error": meta.get("error", ""),
            "has_state": isinstance(state, dict) and "error" not in (state or {}),
            "sub_queries": 0,
            "status_counts": {},
            "pending": 0,
            "done": 0,
            "done_with_refs": 0,
            "refs_fill_rate": None,
            "evidence": 0,
            "refs_missing": 0,
            "gaps": [],
            "zero_reasons": {},
            "retrieval_error_subqueries": 0,
            "retried_subqueries": 0,
            "retry_recovered": 0,
        }
        if not row["has_state"]:
            rows.append(row)
            continue
        items = state.get("items", [])
        row["sub_queries"] = len(items)
        counts: dict[str, int] = {}
        for item in items:
            status = item.get("status", "")
            counts[status] = counts.get(status, 0) + 1
        row["status_counts"] = counts
        row["pending"] = counts.get("pending", 0) + counts.get("running", 0)
        done_items = [x for x in items if x.get("status") == "done"]
        row["done"] = len(done_items)
        row["done_with_refs"] = sum(1 for x in done_items if x.get("evidence_refs"))
        if done_items:
            row["refs_fill_rate"] = round(row["done_with_refs"] / len(done_items), 4)
        evidence = state.get("evidence", [])
        evidence_ids = {e.get("citation_id") for e in evidence}
        row["evidence"] = len(evidence)
        row["refs_missing"] = sum(
            1
            for item in items
            for cid in item.get("evidence_refs", [])
            if cid not in evidence_ids
        )
        row["gaps"] = state.get("gaps", [])
        row["retrieval_error_subqueries"] = sum(
            1 for item in items if item.get("retrieval_errors")
        )
        row["retried_subqueries"] = sum(
            1 for item in items if item.get("attempts", 0) >= 2
        )
        row["retry_recovered"] = sum(
            1
            for item in items
            if item.get("attempts", 0) >= 2 and item.get("evidence_refs")
        )
        zero: dict[str, int] = {}
        for item in items:
            reason = item.get("zero_reason") or ""
            if reason:
                zero[reason] = zero.get(reason, 0) + 1
        row["zero_reasons"] = zero
        rows.append(row)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", action="append", default=None)
    parser.add_argument("--out", default=str(OUT))
    args = parser.parse_args()

    roots = [Path(x) for x in args.root] if args.root else [
        ROOT / "outputs" / "评测资产" / "工作记忆" / "长任务卷" / "work" / "p0long",
        ROOT / "outputs" / "评测资产" / "工作记忆" / "长任务卷" / "work" / "p0mt",
    ]
    rows = [row for root in roots for row in audit_root(root)]
    runs_with_state = [r for r in rows if r["has_state"]]
    done = sum(r["done"] for r in runs_with_state)
    done_refs = sum(r["done_with_refs"] for r in runs_with_state)
    aggregate = {
        "runs": len(rows),
        "runs_with_state": len(runs_with_state),
        "sub_queries": sum(r["sub_queries"] for r in runs_with_state),
        "pending": sum(r["pending"] for r in runs_with_state),
        "done": done,
        "done_with_refs": done_refs,
        "refs_fill_rate": round(done_refs / done, 4) if done else None,
        "evidence": sum(r["evidence"] for r in runs_with_state),
        "refs_missing": sum(r["refs_missing"] for r in runs_with_state),
        "retrieval_error_subqueries": sum(
            r["retrieval_error_subqueries"] for r in runs_with_state
        ),
        "retried_subqueries": sum(r["retried_subqueries"] for r in runs_with_state),
        "retry_recovered": sum(r["retry_recovered"] for r in runs_with_state),
        "runs_with_errors": sum(1 for r in rows if r["error"]),
    }
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "roots": [str(r) for r in roots],
        "aggregate": aggregate,
        "runs": rows,
    }
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "state_audit.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    lines = ["# 工作记忆 P0 状态审计", ""]
    lines.append(
        "- 运行 {}；有 state {}；子查询 {}；未终态 {}；done {}；有证据 {}（填充率 {}）；证据台账 {}；引用缺失 {}".format(
            aggregate["runs"], aggregate["runs_with_state"], aggregate["sub_queries"],
            aggregate["pending"], aggregate["done"], aggregate["done_with_refs"],
            aggregate["refs_fill_rate"], aggregate["evidence"], aggregate["refs_missing"],
        )
    )
    lines.append("")
    lines.append("| 运行 | 子查询 | 状态 | 未终态 | done有证据 | 证据数 | 缺口 | 检索错误 | 补查/恢复 | zero_reason |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        lines.append(
            "| {} | {} | {} | {} | {}/{} | {} | {} | {} | {}/{} | {} |".format(
                r["tag"], r["sub_queries"], r["status_counts"], r["pending"],
                r["done_with_refs"], r["done"], r["evidence"], ",".join(map(str, r["gaps"])) or "-",
                r["retrieval_error_subqueries"], r["retried_subqueries"],
                r["retry_recovered"], r["zero_reasons"] or "-",
            )
        )
    (out_dir / "state_audit.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(aggregate, ensure_ascii=True))
    print("out:", out_dir)


if __name__ == "__main__":
    main()
