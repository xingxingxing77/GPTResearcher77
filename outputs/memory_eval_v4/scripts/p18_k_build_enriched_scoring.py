# -*- coding: utf-8 -*-
"""Build the 27-entry enriched-text scoring package (option 2 pilot, label-only).

Same entries/queries/must-have facts/rubric as the option-1 scoring package;
only memory_text is replaced by the enriched record. Group labels stay in the
key file, not in the rater package.
"""
import json
from pathlib import Path

DEV = Path(r"E:\GPT Researcher\outputs\memory_eval_v4\dev")
inp = json.loads((DEV / "handoff/utility_scoring_input.json").read_text(encoding="utf-8"))
key = json.loads((DEV / "p18_i_utility_key.json").read_text(encoding="utf-8"))
enr = {r["memory_id"]: r["enriched_text"] for r in
       json.loads((DEV / "handoff/enriched_memories.json").read_text(encoding="utf-8"))["records"]}
orig = {r["entry_id"]: r["final_score"] for r in
        json.loads((DEV / "handoff/utility_scores_final.json").read_text(encoding="utf-8"))["rows"]}
kmap = {r["entry_id"]: r for r in key}
rows = []
for e in inp["entries"]:
    k = kmap[e["entry_id"]]
    rows.append({
        "entry_id": e["entry_id"],
        "query": e["query"],
        "memory_text": enr[k["memory_id"]],
        "must_have_facts": e["must_have_facts"],
    })
(DEV / "handoff/utility_scoring_enriched_input.json").write_text(json.dumps({
    "note": "盲评输入（扩写版）：27 条，已打乱，不含组别/记忆编号/标签。与上一版条目相同，仅记忆文本换成分级扩写后的记录。",
    "rubric": inp["rubric"],
    "entries": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
(DEV / "p18_k_compare_key.json").write_text(json.dumps(
    [{"entry_id": k["entry_id"], "group": k["group"], "qid": k["qid"], "memory_id": k["memory_id"],
      "original_score": orig[k["entry_id"]]} for k in key], ensure_ascii=False, indent=1), encoding="utf-8")
print("rows:", len(rows))
