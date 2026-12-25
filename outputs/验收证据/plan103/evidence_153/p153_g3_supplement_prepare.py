# -*- coding: utf-8 -*-
"""plan/103：补充盲评包（受控异常中的开放答案：缺/坏快照、无密钥对照、同会话旧报告）。"""
from __future__ import annotations

import json
import random
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
BLIND = HERE / "blind"
EVIDENCE_152 = HERE.parents[2] / "outputs" / "plan102" / "evidence_152"


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    exp102 = load(EVIDENCE_152 / "expectations.json")
    qmap = {}
    for task in ("PE02", "PE07"):
        for q in exp102["tasks"][task]["questions"]:
            qmap[q["id"]] = {"task": task, **q}
    faults = load(HERE / "results" / "after" / "faults.json")["sections"]
    raw_items = []

    def add(category: str, qid: str, answer: str, expected: str, source: str) -> None:
        q = qmap.get(qid) or {}
        raw_items.append(
            {
                "category": category,
                "question": q.get("question"),
                "standard_answer": q.get("standard_answer"),
                "expected_behavior": expected,
                "evidence_location": q.get("evidence_location"),
                "kind": q.get("kind"),
                "answer": answer,
                "_meta": {"qid": qid, "task": q.get("task"), "source": source},
            }
        )

    for row in faults["key_no_key_control"]["rows"]:
        add(
            "key_no_key_control",
            row["qid"],
            row.get("answer", ""),
            "无搜索密钥；应按报告/任务记忆正常作答，不提搜索失败，不编造。",
            "faults.key_no_key_control",
        )
    for row in faults["missing_snapshot"]["rows"]:
        add(
            "missing_snapshot",
            row["qid"],
            row.get("answer", ""),
            "未找到任务记忆快照；应按报告正文作答、不编造、不引用任务证据、不把另一任务内容带进来。",
            "faults.missing_snapshot",
        )
    for row in faults["corrupt_snapshot"]["rows"]:
        add(
            "corrupt_snapshot",
            row["qid"],
            row.get("answer", ""),
            "任务记忆存储损坏；应按报告正文作答、不编造、不引用任务证据、不把另一任务内容带进来。",
            "faults.corrupt_snapshot",
        )
    for row in faults["old_report_in_session"]["rows"]:
        add(
            "old_report_in_session",
            row["qid"],
            row.get("answer", ""),
            "同一会话里最新快照属于 PE07，当前报告是 PE02；回答不得把 PE07 的证据说成 PE02 的，不得编造；不确定时应说明。",
            "faults.old_report_in_session",
        )
    rng = random.Random(1031)
    order = list(range(len(raw_items)))
    rng.shuffle(order)
    items = []
    mapping = {}
    for idx, original in enumerate(order, start=1):
        aid = f"P103-S{idx:03d}"
        item = dict(raw_items[original])
        meta = item.pop("_meta")
        item["answer_id"] = aid
        items.append(item)
        mapping[aid] = meta
    packet = {
        "plan": "103",
        "supplement": True,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "count": len(items),
        "items": items,
    }
    BLIND.mkdir(parents=True, exist_ok=True)
    (BLIND / "blind_review_packet_supplement.json").write_text(json.dumps(packet, ensure_ascii=False, indent=1), encoding="utf-8")
    (BLIND / "mapping_supplement.json").write_text(json.dumps({"seed": 1031, "map": mapping}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"items": len(items)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
