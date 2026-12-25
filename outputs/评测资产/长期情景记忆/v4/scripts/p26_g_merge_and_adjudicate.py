# -*- coding: utf-8 -*-
"""p26 增量评分合并 + 分歧裁定包构建（分差 ≥0.25）。"""
import hashlib
import json
import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
HANDOFF = DEV / "handoff"
SHA = lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()

inp = json.loads((HANDOFF / "utility_scoring_p26_input.json").read_text(encoding="utf-8"))
entries = {e["entry_id"]: e for e in inp["entries"]}
rater1 = {r["entry_id"]: r for r in json.loads(
    (HANDOFF / "utility_scores_p26_rater1.json").read_text(encoding="utf-8"))}
r2key = json.loads((DEV / "p26_rater2_key.json").read_text(encoding="utf-8"))
r2map = {m["review_id"]: m["entry_id"] for m in r2key["mapping"]}
rater2 = {r2map[r["review_id"]]: r for r in json.loads(
    (HANDOFF / "utility_scores_p26_rater2.json").read_text(encoding="utf-8"))}

disputes = [eid for eid, r2 in rater2.items()
            if abs(float(rater1[eid]["score"]) - float(r2["score"])) >= 0.25]
print("复核", len(rater2), "条，分歧 ≥0.25:", len(disputes), disputes)
for eid in disputes:
    print(f"  {eid}: r1={rater1[eid]['score']} r2={rater2[eid]['score']}")
    print(f"    r1: {rater1[eid]['reason'][:100]}")
    print(f"    r2: {r2['reason'][:100]}")

agree = {eid: rater1[eid]["score"] for eid in rater2 if eid not in disputes}
(DEV / "p26_merge_status.json").write_text(json.dumps({
    "reviewed": len(rater2), "agree": agree, "disputes": disputes,
}, ensure_ascii=False, indent=1), encoding="utf-8")

rows = []
order = sorted(disputes, key=lambda x: SHA("p26adj|" + x))
for i, eid in enumerate(order, 1):
    e = entries[eid]
    rows.append({
        "case_id": f"Q{i:02d}",
        "query": e["query"],
        "memory_text": e["memory_text"],
        "reference_answer": e["reference_answer"],
        "rater1": {"score": rater1[eid]["score"], "reason": rater1[eid]["reason"]},
        "rater2": {"score": rater2[eid]["score"], "reason": rater2[eid]["reason"]},
    })
(HANDOFF / "adjudication_p26_input.json").write_text(json.dumps({
    "note": "p26 增量 31 条评分的分歧裁定包（分差 ≥0.25，匿名）。",
    "entries": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
(DEV / "p26_adjudication_key.json").write_text(json.dumps({
    "mapping": [{"case_id": r["case_id"], "entry_id": eid} for r, eid in zip(rows, order)]
}, ensure_ascii=False, indent=1), encoding="utf-8")
print("裁定包:", len(rows), "条")
