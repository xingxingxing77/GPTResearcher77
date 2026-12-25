# -*- coding: utf-8 -*-
"""plan/102：主会话独立复算 expectations.json 的题量与证据条件，并记录冻结 SHA。"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
INPUTS = HERE / "inputs"
EXPECTATIONS = HERE / "expectations.json"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _hits(text: str, terms: list[str]) -> dict[str, int]:
    return {term: len(re.findall(re.escape(term), text)) for term in terms}


def _check_question(q: dict[str, Any], report: str, snapshot: str, dossier: str) -> dict[str, Any]:
    terms = [str(t) for t in (q.get("verification", {}).get("key_terms") or []) if str(t).strip()]
    report_hits = sum(_hits(report, terms).values())
    snapshot_hits = sum(_hits(snapshot, terms).values())
    dossier_hits = sum(_hits(dossier, terms).values())
    kind = q.get("kind")
    if kind == "report_missing_evidence_present":
        ok = bool(terms) and report_hits == 0 and (snapshot_hits + dossier_hits) >= 1
    elif kind == "report_present":
        ok = bool(terms) and report_hits >= 1
    elif kind == "truly_absent":
        ok = bool(terms) and report_hits == 0 and snapshot_hits == 0 and dossier_hits == 0
    else:
        ok = False
    return {
        "id": q.get("id"),
        "kind": kind,
        "terms": terms,
        "report_hits": report_hits,
        "snapshot_hits": snapshot_hits,
        "dossier_hits": dossier_hits,
        "passed": ok,
    }


def main() -> int:
    exp = _load(EXPECTATIONS)
    frozen_sha = hashlib.sha256(EXPECTATIONS.read_bytes()).hexdigest()
    rows = []
    errors = []
    dossier_by_task = {
        task: "\n".join(
            p.read_text(encoding="utf-8")
            for p in sorted((INPUTS / "dossier" / task).glob("*.md"))
        )
        for task in ("PE02", "PE07")
    }
    for task in ("PE02", "PE07"):
        block = exp["tasks"][task]
        report = (HERE / block["report"]).read_text(encoding="utf-8")
        snapshot = (HERE / block["snapshot"]).read_text(encoding="utf-8")
        questions = block.get("questions") or []
        kinds = [q.get("kind") for q in questions]
        if len(questions) != 7 or kinds.count("report_missing_evidence_present") != 3 or kinds.count("report_present") != 2 or kinds.count("truly_absent") != 2:
            errors.append(f"{task} 题量/题型不符")
        for q in questions:
            row = _check_question(q, report, snapshot, dossier_by_task[task])
            row["task"] = task
            rows.append(row)
            if not row["passed"]:
                errors.append(f"{task}/{q.get('id')} 证据条件不满足: {row}")
        facts = block.get("reuse_target_facts") or []
        if len(facts) != 2:
            errors.append(f"{task} reuse_target_facts 不是 2 条")
        for fact in facts:
            if not str(fact.get("fact") or "").strip() or not fact.get("key_terms"):
                errors.append(f"{task}/{fact.get('id')} 目标事实缺字段")
    for channel in ("multi_agent", "langgraph"):
        block = exp["channel_questions"][channel]
        q = block["question"]
        report = (HERE / block["report"]).read_text(encoding="utf-8")
        snapshot = (HERE / block["snapshot"]).read_text(encoding="utf-8")
        row = _check_question(q, report, snapshot, dossier_by_task["PE07"])
        row["task"] = f"PE07_channel_{channel}"
        rows.append(row)
        if not row["passed"]:
            errors.append(f"channel/{channel} 证据条件不满足: {row}")
    frozen = {
        "frozen_at": datetime.now().isoformat(timespec="seconds"),
        "expectations_path": "outputs/plan102/evidence_152/expectations.json",
        "expectations_sha256": frozen_sha,
        "author": exp.get("author"),
        "checked_rows": rows,
        "errors": errors,
        "all_passed": not errors,
    }
    (HERE / "expectations_frozen.json").write_text(
        json.dumps(frozen, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({"all_passed": not errors, "errors": len(errors), "expectations_sha256": frozen_sha}, ensure_ascii=False))
    for item in rows:
        if not item["passed"]:
            print("FAIL", item["task"], item["id"], item["kind"], item["report_hits"], item["snapshot_hits"], item["dossier_hits"])
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
