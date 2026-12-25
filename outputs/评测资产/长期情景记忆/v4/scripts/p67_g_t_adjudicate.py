# -*- coding: utf-8 -*-
"""frozen_set_v8 评分合并 + 分歧裁定包构建（分差 ≥0.25）。

输入：handoff/v8_t_answers_scoring_part{1,2}.json、v8_t_scores_rater1_part{1,2}.json、
      v8_t_answers_rater2_input.json、work/frozen_v8_t_rater2_key.json、handoff/v8_t_scores_rater2.json
输出：work/frozen_v8_t_merge_status.json、handoff/v8_t_adjudication_input.json、work/frozen_v8_t_adjudication_key.json
"""
import hashlib
import io
import json
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
HANDOFF = ROOT / "outputs/评测资产/长期情景记忆/v4/dev/handoff"
SHA = lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()

entries = {}
for p in (1, 2):
    for e in json.loads((HANDOFF / f"v8_t_answers_scoring_part{p}.json").read_text(encoding="utf-8"))["entries"]:
        entries[e["entry_id"]] = e
rater1 = {}
for p in (1, 2):
    for r in json.loads((HANDOFF / f"v8_t_scores_rater1_part{p}.json").read_text(encoding="utf-8")):
        rater1[r["entry_id"]] = r
r2key = json.loads((WORK / "frozen_v8_t_rater2_key.json").read_text(encoding="utf-8"))
r2map = {m["review_id"]: m["entry_id"] for m in r2key["mapping"]}
rater2 = {r2map[r["review_id"]]: r for r in json.loads((HANDOFF / "v8_t_scores_rater2.json").read_text(encoding="utf-8"))}

disputes = [eid for eid, r2 in rater2.items()
            if abs(float(rater1[eid]["score"]) - float(r2["score"])) >= 0.25]
print("复核", len(rater2), "条，分歧 ≥0.25:", len(disputes), disputes)
for eid in disputes:
    print(f"  {eid}: r1={rater1[eid]['score']} r2={rater2[eid]['score']}")
    print(f"    r1: {str(rater1[eid].get('reason',''))[:100]}")
    print(f"    r2: {str(rater2[eid].get('reason',''))[:100]}")

agree = {eid: rater1[eid]["score"] for eid in rater2 if eid not in disputes}
(WORK / "frozen_v8_t_merge_status.json").write_text(json.dumps({
    "reviewed": len(rater2), "agree": agree, "disputes": disputes,
}, ensure_ascii=False, indent=1), encoding="utf-8")

rows = []
order = sorted(disputes, key=lambda x: SHA("v5adj|" + x))
for i, eid in enumerate(order, 1):
    e = entries[eid]
    rows.append({
        "case_id": f"Q{i:02d}",
        "query": e["query"],
        "answer": e["answer"],
        "reference_answer": e["reference_answer"],
        "rater1": {"score": rater1[eid]["score"], "reason": rater1[eid].get("reason", "")},
        "rater2": {"score": rater2[eid]["score"], "reason": rater2[eid].get("reason", "")},
    })
(HANDOFF / "v8_t_adjudication_input.json").write_text(json.dumps({
    "note": "frozen_set_v8 答案评分的分歧裁定包（分差 ≥0.25，匿名；裁定员独立重新评分，不倾向任何一方）。",
    "entries": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
(WORK / "frozen_v8_t_adjudication_key.json").write_text(json.dumps({
    "mapping": [{"case_id": r["case_id"], "entry_id": eid} for r, eid in zip(rows, order)]
}, ensure_ascii=False, indent=1), encoding="utf-8")
print("裁定包:", len(rows), "条")
