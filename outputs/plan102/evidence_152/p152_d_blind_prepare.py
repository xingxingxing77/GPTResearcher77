# -*- coding: utf-8 -*-
"""plan/102 步骤 7 准备：把追问+通道答案随机匿名化，生成盲评包与映射（映射不交评分者）。"""
from __future__ import annotations

import hashlib
import json
import random
from datetime import datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
INPUTS = HERE / "inputs"
RESULTS = HERE / "results"
BLIND = HERE / "blind"


def _evidence_excerpts(snapshot_path: Path) -> list[dict[str, Any]]:
    snap = json.loads(snapshot_path.read_text(encoding="utf-8"))
    rows = []
    for item in snap.get("evidence") or []:
        if not isinstance(item, dict):
            continue
        rows.append(
            {
                "citation_id": item.get("citation_id"),
                "title": item.get("title") or "",
                "url": item.get("url") or "",
                "excerpt": item.get("excerpt") or item.get("text") or "",
                "fetched_at": item.get("fetched_at") or "",
            }
        )
    return rows


def _materials() -> dict[str, dict[str, Any]]:
    return {
        "PE02": {
            "report": (INPUTS / "PE02" / "backend_turn1_report.md").read_text(encoding="utf-8"),
            "evidence_excerpts": _evidence_excerpts(INPUTS / "PE02" / "backend_turn1_snapshot.json"),
        },
        "PE07_multi_agent": {
            "report": (INPUTS / "PE07" / "backend_turn1_report.md").read_text(encoding="utf-8"),
            "evidence_excerpts": _evidence_excerpts(INPUTS / "PE07" / "backend_turn1_snapshot.json"),
        },
        "PE07_langgraph": {
            "report": (INPUTS / "PE07" / "langgraph_turn1_report.md").read_text(encoding="utf-8"),
            "evidence_excerpts": _evidence_excerpts(INPUTS / "PE07" / "langgraph_turn1_snapshot.json"),
        },
    }


def main() -> None:
    BLIND.mkdir(parents=True, exist_ok=True)
    answers_doc = json.loads((RESULTS / "followup_answers.json").read_text(encoding="utf-8"))
    rows = answers_doc.get("answers") or []
    selected = []
    for row in rows:
        phase = str(row.get("phase") or "")
        if phase == "followup" or phase.startswith("channel:"):
            selected.append(row)
    if len(selected) != 32:
        raise RuntimeError(f"期望 32 条盲评答案，实际 {len(selected)}")
    # 确定性随机（脚本+种子记录在映射中；评分者看不到映射）
    shuffle_seed = 20261219
    order = list(range(len(selected)))
    random.Random(shuffle_seed).shuffle(order)
    items = []
    mapping = []
    for index, source_index in enumerate(order, 1):
        row = selected[source_index]
        anonymous_id = f"B{index:03d}"
        phase = str(row.get("phase") or "")
        if phase.startswith("channel:"):
            channel = phase.split(":", 1)[1]
            material_key = f"PE07_{'multi_agent' if channel == 'multi_agent' else 'langgraph'}"
        else:
            material_key = "PE02" if row.get("task") == "PE02" else "PE07_multi_agent"
        items.append(
            {
                "anonymous_id": anonymous_id,
                "material_key": material_key,
                "question": row.get("question"),
                "standard_answer": row.get("standard_answer"),
                "evidence_location": row.get("evidence_location"),
                "answer": row.get("answer"),
            }
        )
        mapping.append(
            {
                "anonymous_id": anonymous_id,
                "mode": row.get("mode"),
                "task": row.get("task"),
                "phase": phase,
                "id": row.get("id"),
                "kind": row.get("kind"),
                "material_key": material_key,
                "call_file": row.get("call_file"),
            }
        )
    packet = {
        "plan": "102",
        "purpose": "工作记忆效果对照盲评",
        "instructions": "只依据每个答案条目、对应的报告材料、标准答案与证据摘句评分；不要猜测开关，不要读取其他文件。",
        "materials": _materials(),
        "items": items,
    }
    (BLIND / "blind_review_packet.json").write_text(
        json.dumps(packet, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    mapping_doc = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "shuffle_seed": shuffle_seed,
        "items": mapping,
        "packet_sha256": hashlib.sha256((BLIND / "blind_review_packet.json").read_bytes()).hexdigest(),
    }
    (BLIND / "mapping.json").write_text(
        json.dumps(mapping_doc, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({"items": len(items), "packet_bytes": (BLIND / "blind_review_packet.json").stat().st_size}, ensure_ascii=False))


if __name__ == "__main__":
    main()
