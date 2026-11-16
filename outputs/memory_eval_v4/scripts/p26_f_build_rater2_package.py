# -*- coding: utf-8 -*-
"""p26 增量 31 条的第二位评估员复核包：25% 分层抽样，按第一位分数分层、层内固定哈希、打乱匿名。"""
import hashlib
import json
import sys
import io
from collections import defaultdict
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/memory_eval_v4/dev"
HANDOFF = DEV / "handoff"
SHA = lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()

inp = json.loads((HANDOFF / "utility_scoring_p26_input.json").read_text(encoding="utf-8"))
entries = {e["entry_id"]: e for e in inp["entries"]}
rater1 = {r["entry_id"]: r for r in json.loads(
    (HANDOFF / "utility_scores_p26_rater1.json").read_text(encoding="utf-8"))}
assert len(entries) == len(rater1) and len(entries) >= 1

by_score = defaultdict(list)
for eid, r in rater1.items():
    by_score[float(r["score"])].append(eid)

# 25% 目标 8 条：每层先按 25% 取整并保底 1 条，再按层大小补/减到目标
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
    pool = sorted(by_score[score], key=lambda x: SHA("p26r2|" + x))
    picked.extend(pool[:quota[score]])
assert len(picked) == target, (len(picked), target)
picked.sort(key=lambda x: SHA("p26r2shuffle|" + x))

rows = []
for i, eid in enumerate(picked, 1):
    e = entries[eid]
    rows.append({"review_id": f"R{i:02d}", "query": e["query"], "memory_text": e["memory_text"],
                 "reference_answer": e["reference_answer"]})

(HANDOFF / "utility_scoring_p26_rater2_input.json").write_text(json.dumps({
    "note": f"p26 增量 31 条的第一位评估员复核包：{target} 条（25%），按第一位分数分层抽样、打乱匿名。",
    "rubric": inp["rubric"],
    "entries": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
(DEV / "p26_rater2_key.json").write_text(json.dumps({
    "mapping": [{"review_id": f"R{i:02d}", "entry_id": eid} for i, eid in enumerate(picked, 1)],
    "rater1_scores": {eid: rater1[eid]["score"] for eid in picked},
    "quota": {str(k): v for k, v in quota.items()},
    "target": target,
}, ensure_ascii=False, indent=1), encoding="utf-8")
print("quota:", {str(k): v for k, v in quota.items()}, "target:", target)
print("picked:", picked)
