# -*- coding: utf-8 -*-
"""p26 增量 31 条最终分固化：rater1 单评 / 双人一致 / 第三人裁定。"""
import json
import sys
import io
from collections import Counter
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
HANDOFF = DEV / "handoff"

key = json.loads((DEV / "p26_scoring_key.json").read_text(encoding="utf-8"))
kmap = {k["entry_id"]: k for k in key}
rater1 = {r["entry_id"]: r for r in json.loads(
    (HANDOFF / "utility_scores_p26_rater1.json").read_text(encoding="utf-8"))}
r2key = json.loads((DEV / "p26_rater2_key.json").read_text(encoding="utf-8"))
r2map = {m["review_id"]: m["entry_id"] for m in r2key["mapping"]}
rater2 = {r2map[r["review_id"]]: r for r in json.loads(
    (HANDOFF / "utility_scores_p26_rater2.json").read_text(encoding="utf-8"))}
merge = json.loads((DEV / "p26_merge_status.json").read_text(encoding="utf-8"))
adjmap = {m["case_id"]: m["entry_id"] for m in json.loads(
    (DEV / "p26_adjudication_key.json").read_text(encoding="utf-8"))["mapping"]}
adj_path = HANDOFF / "adjudication_result_p26.json"
adj = {adjmap[r["case_id"]]: r for r in json.loads(adj_path.read_text(encoding="utf-8"))} if adj_path.exists() else {}

rows = []
for eid, k in kmap.items():
    if eid in adj:
        final = float(adj[eid]["final_score"])
        source = "adjudicator"
        ref_ok = adj[eid].get("final_reference_ok", "yes")
        reason = adj[eid].get("reason", "")
    elif eid in rater2:
        assert float(rater2[eid]["score"]) == float(rater1[eid]["score"]), eid
        final = float(rater1[eid]["score"])
        source = "both_agree"
        ref_ok = rater1[eid].get("reference_ok", "yes")
        reason = rater1[eid].get("reason", "")
    else:
        final = float(rater1[eid]["score"])
        source = "rater1"
        ref_ok = rater1[eid].get("reference_ok", "yes")
        reason = rater1[eid].get("reason", "")
    rows.append({
        "entry_id": eid, "qid": k["qid"], "memory_id": k["memory_id"],
        "text_version": k["text_version"], "is_evidence": k["is_evidence"],
        "final_score": final, "score_source": source,
        "final_reference_ok": ref_ok, "reason": reason,
    })
assert len(rows) == len(key)
(DEV / "p26_final_scores.json").write_text(json.dumps({
    "note": "p26 增量 31 条最终分：首位评估员全评，第二位 25% 分层复核，分歧 ≥0.25 第三人裁定。",
    "score_dist": {str(k): v for k, v in Counter(r["final_score"] for r in rows).items()},
    "source_dist": dict(Counter(r["score_source"] for r in rows)),
    "rows": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
print("dist:", dict(Counter(r["final_score"] for r in rows)))
print("source:", dict(Counter(r["score_source"] for r in rows)))
print("ref_ok:", dict(Counter(r["final_reference_ok"] for r in rows)))
