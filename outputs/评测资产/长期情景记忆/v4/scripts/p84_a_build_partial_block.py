# -*- coding: utf-8 -*-
"""组装 plan/30 的冻结测试块：正例/负例/护栏。"""
import io
import json
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
O = ROOT / "outputs/评测资产/长期情景记忆/v4"
W = O / "frozen/work"

hard = json.loads((O / "hard_questions/难题目-2026-11-16.json").read_text(encoding="utf-8"))["queries"]
hard_by_id = {q["id"]: q for q in hard}
blind = json.loads((O / "human_questions/独立盲出题-2026-11-18.json").read_text(encoding="utf-8"))["questions"]
blind_by_id = {q["id"]: q for q in blind}
v5 = json.loads((W / "frozen_set_q.json").read_text(encoding="utf-8"))["queries"]
v5_by_id = {q["id"]: q for q in v5}
v8 = json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]


def hard_item(qid):
    q = hard_by_id[qid]
    return {"id": qid, "source": "hard", "label": q.get("label"), "q": q["q"],
            "evidence": q.get("evidence") or [], "missing": q.get("missing")}


def blind_item(qid):
    q = blind_by_id[qid]
    return {"id": qid, "source": "blind", "label": q.get("type"), "q": q["question"],
            "expected": q.get("expected_points") or []}


def v5_item(qid):
    q = v5_by_id[qid]
    return {"id": "V" + qid, "source": "v5_data_gap", "label": q.get("label"), "q": q["q"]}


block = {
    "note": "plan/30 冻结测试块；positive=判全拒的部分题；negative=库内确实缺；l2/unrelated/direct 为护栏。",
    "positive": [hard_item(f"H{i}") for i in range(21, 27)]
                + [blind_item(i) for i in (20, 21, 25, 26, 27, 28)],
    "negative": [v5_item(f"Q{i}") for i in range(21, 27)],
    "l2": [hard_item(f"H{i}") for i in range(27, 31)],
    "unrelated": [
        {"id": q["id"], "source": "v8_irrelevant", "label": q.get("label"), "q": q["q"]}
        for q in v8 if q.get("label") == "irrelevant"
    ],
    "direct": [blind_item(i) for i in (1, 2, 7, 11, 17)],
}
(W / "partial_fallback_block.json").write_text(json.dumps(block, ensure_ascii=False, indent=1), encoding="utf-8")
print({k: len(v) for k, v in block.items() if isinstance(v, list)})
