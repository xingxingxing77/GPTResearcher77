# -*- coding: utf-8 -*-
"""合并两位盲评员的批次评分，挑出总分相差超过 1 分的条目生成第三人裁定包。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parents[1]
BLIND = HERE / "blind"
FROZEN = HERE / "exam_frozen"


def read_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    mapping = read_json(BLIND / "mapping.json")
    items_by_id = {}
    for batch_path in sorted((BLIND / "packets").glob("batch_*.json")):
        batch = read_json(batch_path, {})
        for item in batch.get("items") or []:
            items_by_id[str(item.get("anonymous_id"))] = item
    expected_ids = {str(x["anonymous_id"]) for x in mapping["items"]}
    merged: dict[str, dict[str, Any]] = {}
    missing: dict[str, list[str]] = {}
    for evaluator in ("evaluator_1", "evaluator_2"):
        scores: dict[str, dict[str, Any]] = {}
        for path in sorted(BLIND.glob(f"{evaluator}_batch_*.json")):
            doc = read_json(path, {})
            for row in doc.get("scores") or []:
                if isinstance(row, dict) and row.get("anonymous_id"):
                    scores[str(row["anonymous_id"])] = row
        missing[evaluator] = sorted(expected_ids - set(scores))
        merged[evaluator] = scores
        (BLIND / f"{evaluator}.json").write_text(
            json.dumps(
                {
                    "evaluator": evaluator,
                    "review_type": "非真人评分（会话内子代理盲评）",
                    "total_items": len(scores),
                    "missing": missing[evaluator],
                    "scores": list(scores.values()),
                },
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
    disputed = []
    for aid in sorted(expected_ids):
        r1 = merged["evaluator_1"].get(aid)
        r2 = merged["evaluator_2"].get(aid)
        if not r1 or not r2:
            continue
        try:
            t1 = float(r1.get("total") or 0.0)
            t2 = float(r2.get("total") or 0.0)
        except Exception:  # noqa: BLE001
            continue
        if abs(t1 - t2) > 1.0:
            disputed.append({"anonymous_id": aid, "item": items_by_id.get(aid), "evaluator_1": r1, "evaluator_2": r2})
    packet = {
        "purpose": "第三位独立最终裁定：只看两位评分员的结论、依据与摘句，判断分歧条目给分。",
        "disputed_ids": [d["anonymous_id"] for d in disputed],
        "items": disputed,
    }
    (BLIND / "adjudication_packet.json").write_text(json.dumps(packet, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"evaluator_1": len(merged["evaluator_1"]), "evaluator_2": len(merged["evaluator_2"]), "missing": missing, "disputed": len(disputed), "disputed_ids": [d["anonymous_id"] for d in disputed]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
