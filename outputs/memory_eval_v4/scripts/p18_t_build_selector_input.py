# -*- coding: utf-8 -*-
"""Build the 45-query selector input: top-5 candidates per empty query, shuffled A-E.

The selector sees query + candidate texts only. No reference answer, rerank score,
utility score or evidence label is included.
"""
import hashlib
import json
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/memory_eval_v4/dev"
HANDOFF = DEV / "handoff"
LOAD = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))
DUMP = lambda p, o: Path(p).write_text(json.dumps(o, ensure_ascii=False, indent=1), encoding="utf-8")
SHA = lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()

INPUT = LOAD(HANDOFF / "utility_scoring_empty225_input.json")
ENTRIES = {e["entry_id"]: e for e in INPUT["entries"]}
KEY = LOAD(DEV / "p18_r_empty225_key.json")
FINAL = {r["entry_id"]: r for r in LOAD(DEV / "p18_r_empty225_final_scores.json")["rows"]}

from collections import defaultdict
byq = defaultdict(list)
for k in KEY:
    byq[k["qid"]].append(k)

rows, key = [], []
for qid in sorted(byq):
    cands = byq[qid]
    assert len(cands) == 5, (qid, len(cands))
    ordered = sorted(cands, key=lambda k: SHA(f"selector|{qid}|{k['entry_id']}"))
    labels = ["A", "B", "C", "D", "E"]
    input_cands = []
    for label, k in zip(labels, ordered):
        eid = k["entry_id"]
        input_cands.append({"label": label, "text": ENTRIES[eid]["memory_text"]})
        key.append({
            "qid": qid, "label": label, "entry_id": eid,
            "rerank_rank": k["rerank_rank"], "rerank_score": k["rerank_score"],
            "is_evidence": k["is_evidence"], "final_score": FINAL[eid]["final_score"],
        })
    rows.append({"qid": qid, "query": ENTRIES[cands[0]["entry_id"]]["query"], "candidates": input_cands})

DUMP(DEV / "p18_t_selector_input.json", {
    "note": "45 条空返回查询的选择器输入：每条查询 5 条候选，A-E 已打乱；只给查询和候选文字。",
    "rows": rows,
})
DUMP(DEV / "p18_t_selector_key.json", key)

print("queries:", len(rows), "| key rows:", len(key))
print("sample:", json.dumps(rows[0], ensure_ascii=False)[:600])
