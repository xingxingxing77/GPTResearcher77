# -*- coding: utf-8 -*-
"""冻结集 68 条的第二位评估员复核包：17 条（25%），按第一位分数分层抽样后打乱匿名。"""
import hashlib
import json
import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/memory_eval_v4/dev"
HANDOFF = DEV / "handoff"
WORK = ROOT / "outputs/memory_eval_v4/frozen/work"
SHA = lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()

inp = json.loads((HANDOFF / "utility_scoring_frozen_v2_joint_input.json").read_text(encoding="utf-8"))
entries = {e["entry_id"]: e for e in inp["entries"]}
rater1 = json.loads((HANDOFF / "utility_scores_frozen_v2_joint_rater1.json").read_text(encoding="utf-8"))
r1 = {r["entry_id"]: r for r in rater1}
assert len(r1) == len(entries) and len(r1) > 0

from collections import defaultdict
by_score = defaultdict(list)
for eid, r in r1.items():
    by_score[float(r["score"])].append(eid)

target = round(0.25 * len(entries))
levels = sorted(by_score, reverse=True)
quota = {s: max(1, round(0.25 * len(by_score[s]))) for s in levels}
quota = {s: min(quota[s], len(by_score[s])) for s in levels}
while sum(quota.values()) > target:
    cand = [s for s in levels if quota[s] >= 2]
    s = max(cand, key=lambda x: (quota[x], x))
    quota[s] -= 1
while sum(quota.values()) < target:
    cand = [s for s in levels if quota[s] < len(by_score[s])]
    s = max(cand, key=lambda x: (len(by_score[x]) / (quota[x] + 1), len(by_score[x]), x))
    quota[s] += 1
print("quota:", {str(k): v for k, v in quota.items()}, "target:", target)

picked = []
for score in levels:
    pool = sorted(by_score[score], key=lambda x: SHA("fzv2r2|" + x))
    picked.extend(pool[:quota[score]])
assert len(picked) == target, (len(picked), target)
picked.sort(key=lambda x: SHA("fzv2r2shuffle|" + x))

rows = []
for i, eid in enumerate(picked, 1):
    e = entries[eid]
    rows.append({"review_id": f"G{i:02d}", "query": e["query"], "memory_text": e["memory_text"],
                 "reference_answer": e["reference_answer"]})

(HANDOFF / "utility_scoring_frozen_v2_joint_rater2_input.json").write_text(json.dumps({
    "note": f"冻结集 v2 {len(entries)} 条的复核包：{target} 条（25%），按第一位分数分层抽样，打乱匿名。",
    "rubric": inp["rubric"],
    "entries": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
(WORK / "frozen_v2_joint_rater2_key.json").write_text(json.dumps({
    "mapping": [{"review_id": f"G{i:02d}", "entry_id": eid} for i, eid in enumerate(picked, 1)],
    "rater1_scores": {eid: r1[eid]["score"] for eid in picked},
}, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"picked {len(picked)}:", picked)
