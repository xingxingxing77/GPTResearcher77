# -*- coding: utf-8 -*-
"""建联合盲评的第二位评估员复核包（25% 分层抽样，按 rater1 分数分层、打乱匿名）。"""
import hashlib
import io
import json
import sys
from collections import defaultdict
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
key = {k["entry_id"]: k for k in json.loads((W / "v8_joint3_key.json").read_text(encoding="utf-8"))["key"]}
rater1 = {}
for p in (1, 2, 3, 4):
    for r in json.loads((H / f"v8_joint3_scores_rater1_part{p}.json").read_text(encoding="utf-8")):
        rater1[r["entry_id"]] = r
assert len(entries) == len(rater1) == 456, (len(entries), len(rater1))

by_score = defaultdict(list)
for eid, r in rater1.items():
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
picked = []
for score in levels:
    pool = sorted(by_score[score], key=lambda x: SHA("joint_r2|" + x))
    picked.extend(pool[:quota[score]])
assert len(picked) == target, (len(picked), target)
picked.sort(key=lambda x: SHA("joint_r2shuffle|" + x))

rows = []
for i, eid in enumerate(picked, 1):
    e = entries[eid]
    rows.append({"review_id": f"R{i:03d}", "query": e["query"], "answer": e["answer"],
                 "reference_answer": e["reference_answer"]})
(H / "v8_joint3_rater2_input.json").write_text(json.dumps({
    "note": f"v8 联合盲评的第二位评估员复核包：{target} 条（25%），按第一位分数分层抽样、打乱匿名。",
    "rubric": json.loads((W / "v8_joint3_key.json").read_text(encoding="utf-8"))["rubric"],
    "entries": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
(W / "v8_joint3_rater2_key.json").write_text(json.dumps({
    "mapping": [{"review_id": f"R{i:03d}", "entry_id": eid} for i, eid in enumerate(picked, 1)],
    "rater1_scores": {eid: rater1[eid]["score"] for eid in picked},
    "quota": {str(k): v for k, v in quota.items()},
    "target": target,
}, ensure_ascii=False, indent=1), encoding="utf-8")
print("quota:", {str(k): v for k, v in quota.items()}, "target:", target)
