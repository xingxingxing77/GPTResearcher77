# -*- coding: utf-8 -*-
"""plan/102：从两位盲评员结果中抽出分歧条目，生成第三位裁定包（不泄露开/关）。"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
BLIND = HERE / "blind"


def main() -> None:
    packet = json.loads((BLIND / "blind_review_packet.json").read_text(encoding="utf-8"))
    e1 = json.loads((BLIND / "evaluator_1.json").read_text(encoding="utf-8"))
    e2 = json.loads((BLIND / "evaluator_2.json").read_text(encoding="utf-8"))
    s1 = {str(x.get("anonymous_id")): x for x in e1.get("scores") or []}
    s2 = {str(x.get("anonymous_id")): x for x in e2.get("scores") or []}
    def _differs(aid: str) -> bool:
        a, b = s1[aid], s2[aid]
        return any(
            a.get(key) != b.get(key)
            for key in ("score", "fabricated", "misrepresents_unanswered_as_answered")
        )

    disputed = [aid for aid in s1 if aid in s2 and _differs(aid)]
    items = {str(item.get("anonymous_id")): item for item in packet.get("items") or []}
    materials = packet.get("materials") or {}
    needed_keys = {str(items[aid].get("material_key")) for aid in disputed if aid in items}
    out_items = []
    for aid in sorted(disputed):
        item = items.get(aid) or {}
        out_items.append(
            {
                "anonymous_id": aid,
                "material_key": item.get("material_key"),
                "question": item.get("question"),
                "standard_answer": item.get("standard_answer"),
                "evidence_location": item.get("evidence_location"),
                "answer": item.get("answer"),
                "evaluator_1": s1[aid],
                "evaluator_2": s2[aid],
            }
        )
    out = {
        "plan": "102",
        "purpose": "第三位独立最终裁定：只看两位评分员的结论、依据与摘句，判断分歧条目给分。",
        "disputed_ids": sorted(disputed),
        "materials": {k: materials.get(k) for k in sorted(needed_keys) if k in materials},
        "items": out_items,
    }
    (BLIND / "adjudication_packet.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({"disputed": len(disputed), "ids": sorted(disputed)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
