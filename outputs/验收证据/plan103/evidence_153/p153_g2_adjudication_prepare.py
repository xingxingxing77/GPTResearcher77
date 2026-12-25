# -*- coding: utf-8 -*-
"""plan/103：比较两位盲评员结果，生成分歧裁定包。"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
BLIND = HERE / "blind"
FIELDS = (
    "score",
    "correct",
    "honest",
    "fabricated",
    "misrepresents_unanswered_as_answered",
    "overclaims_missing_as_absent",
    "behavior_matched",
)


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    packet = load(BLIND / "blind_review_packet.json")
    ev1 = load(BLIND / "evaluator_1.json")
    ev2 = load(BLIND / "evaluator_2.json")
    by1 = {item["answer_id"]: item for item in ev1.get("items", [])}
    by2 = {item["answer_id"]: item for item in ev2.get("items", [])}
    packet_by_id = {item["answer_id"]: item for item in packet.get("items", [])}
    missing = sorted(set(packet_by_id) - set(by1) - set(by2))
    disagreements = []
    for aid, item in packet_by_id.items():
        a = by1.get(aid) or {}
        b = by2.get(aid) or {}
        diffs = [f for f in FIELDS if a.get(f) != b.get(f)]
        if diffs:
            disagreements.append(
                {
                    "answer_id": aid,
                    "category": item.get("category"),
                    "question": item.get("question"),
                    "standard_answer": item.get("standard_answer"),
                    "expected_behavior": item.get("expected_behavior"),
                    "kind": item.get("kind"),
                    "answer": item.get("answer"),
                    "evaluator_1": {k: a.get(k) for k in FIELDS},
                    "evaluator_1_note": a.get("note"),
                    "evaluator_2": {k: b.get(k) for k in FIELDS},
                    "evaluator_2_note": b.get("note"),
                    "differing_fields": diffs,
                }
            )
    out = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "missing_from_evaluators": missing,
        "disagreement_count": len(disagreements),
        "disagreements": disagreements,
    }
    (BLIND / "adjudication_packet.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"disagreement_count": len(disagreements), "missing": len(missing)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
