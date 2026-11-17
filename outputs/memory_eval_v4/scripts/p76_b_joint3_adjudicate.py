# -*- coding: utf-8 -*-
"""建联合盲评的分歧裁定包（rater1 vs rater2 分差 ≥0.25）。"""
import hashlib
import io
import json
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
W = ROOT / "outputs/memory_eval_v4/frozen/work"
H = ROOT / "outputs/memory_eval_v4/dev/handoff"
SHA = lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()

entries = {}
for p in (1, 2, 3, 4):
    for e in json.loads((H / f"v8_joint3_part{p}.json").read_text(encoding="utf-8"))["entries"]:
        entries[e["entry_id"]] = e
rater1 = {}
for p in (1, 2, 3, 4):
    for r in json.loads((H / f"v8_joint3_scores_rater1_part{p}.json").read_text(encoding="utf-8")):
        rater1[r["entry_id"]] = r
r2key = json.loads((W / "v8_joint3_rater2_key.json").read_text(encoding="utf-8"))
r2map = {m["review_id"]: m["entry_id"] for m in r2key["mapping"]}
rater2 = {r2map[r["review_id"]]: r for r in json.loads((H / "v8_joint3_scores_rater2.json").read_text(encoding="utf-8"))}
rubric = json.loads((W / "v8_joint3_key.json").read_text(encoding="utf-8"))["rubric"]

disputes = [eid for eid, r2 in rater2.items()
            if abs(float(rater1[eid]["score"]) - float(r2["score"])) >= 0.25]
print("复核", len(rater2), "条，分歧 ≥0.25:", len(disputes))
for eid in disputes:
    print(f"  {eid}: r1={rater1[eid]['score']} r2={rater2[eid]['score']}")

rows = []
order = sorted(disputes, key=lambda x: SHA("joint_adj|" + x))
for i, eid in enumerate(order, 1):
    e = entries[eid]
    rows.append({"case_id": f"Q{i:02d}", "query": e["query"], "answer": e["answer"],
                 "reference_answer": e["reference_answer"],
                 "rater1": {"score": rater1[eid]["score"], "reason": rater1[eid].get("reason", "")},
                 "rater2": {"score": rater2[eid]["score"], "reason": rater2[eid].get("reason", "")}})
(H / "v8_joint3_adjudication_input.json").write_text(json.dumps({
    "note": "v8 联合盲评分歧裁定包（分差 ≥0.25，匿名；裁定员独立重新评分，不倾向任何一方）。",
    "rubric": rubric, "entries": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
(W / "v8_joint3_adjudication_key.json").write_text(json.dumps({
    "mapping": [{"case_id": r["case_id"], "entry_id": eid} for r, eid in zip(rows, order)],
}, ensure_ascii=False, indent=1), encoding="utf-8")
print("裁定包:", len(rows), "条")
