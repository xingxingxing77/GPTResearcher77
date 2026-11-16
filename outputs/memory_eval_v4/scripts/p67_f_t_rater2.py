# -*- coding: utf-8 -*-
"""frozen_set_v8 第二位评估员复核包：25% 分层抽样（按 rater1 分数分层、层内固定哈希、打乱匿名）。

输入：handoff/v8_t_scores_rater1_part{1,2}.json（合并）
输出：handoff/v8_t_answers_rater2_input.json + work/frozen_v8_t_rater2_key.json
"""
import hashlib
import io
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
WORK = ROOT / "outputs/memory_eval_v4/frozen/work"
HANDOFF = ROOT / "outputs/memory_eval_v4/dev/handoff"
SHA = lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()

pkg_parts = [json.loads((HANDOFF / f"v8_t_answers_scoring_part{p}.json").read_text(encoding="utf-8")) for p in (1, 2)]
entries = {e["entry_id"]: e for part in pkg_parts for e in part["entries"]}
rubric = pkg_parts[0]["rubric"]

rater1 = {}
for p in (1, 2):
    for r in json.loads((HANDOFF / f"v8_t_scores_rater1_part{p}.json").read_text(encoding="utf-8")):
        rater1[r["entry_id"]] = r
assert len(entries) == len(rater1), (len(entries), len(rater1))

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
    pool = sorted(by_score[score], key=lambda x: SHA("v5r2|" + x))
    picked.extend(pool[:quota[score]])
assert len(picked) == target, (len(picked), target)
picked.sort(key=lambda x: SHA("v5r2shuffle|" + x))

rows = []
for i, eid in enumerate(picked, 1):
    e = entries[eid]
    rows.append({"review_id": f"R{i:02d}", "query": e["query"], "answer": e["answer"],
                 "reference_answer": e["reference_answer"]})

(HANDOFF / "v8_t_answers_rater2_input.json").write_text(json.dumps({
    "note": f"frozen_set_v8 处理臂答案盲评的第二位评估员复核包：{target} 条（25%），按第一位分数分层抽样、打乱匿名。评分档位与规则同主包 rubric。",
    "rubric": rubric,
    "entries": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
(WORK / "frozen_v8_t_rater2_key.json").write_text(json.dumps({
    "mapping": [{"review_id": f"R{i:02d}", "entry_id": eid} for i, eid in enumerate(picked, 1)],
    "rater1_scores": {eid: rater1[eid]["score"] for eid in picked},
    "quota": {str(k): v for k, v in quota.items()},
    "target": target,
}, ensure_ascii=False, indent=1), encoding="utf-8")
print("quota:", {str(k): v for k, v in quota.items()}, "target:", target)
print("picked:", picked)
