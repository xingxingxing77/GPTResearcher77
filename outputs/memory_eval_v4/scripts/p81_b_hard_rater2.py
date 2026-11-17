# -*- coding: utf-8 -*-
"""难题集产品链：第二位评估员 25% 分层复核包。"""
import hashlib, io, json, sys
from collections import defaultdict
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
W = Path(r"E:\GPT Researcher\outputs\memory_eval_v4\frozen/work")
H = Path(r"E:\GPT Researcher\outputs\memory_eval_v4\dev/handoff")
SHA = lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()
entries = {}
for p in (1, 2):
    for e in json.loads((H / f"hard_product_pkg_part{p}.json").read_text(encoding="utf-8"))["entries"]:
        entries[e["entry_id"]] = e
key = {k["entry_id"]: k for k in json.loads((W / "hard_product_key.json").read_text(encoding="utf-8"))["key"]}
rater1 = {}
for p in (1, 2):
    for r in json.loads((H / f"hard_product_scores_rater1_part{p}.json").read_text(encoding="utf-8")):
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
    s = max(cand, key=lambda x: (quota[x], x)); quota[s] -= 1
while sum(quota.values()) < target:
    cand = [s for s in levels if quota[s] < len(by_score[s])]
    s = max(cand, key=lambda x: (len(by_score[x]) / (quota[x] + 1), len(by_score[x]), x)); quota[s] += 1
picked = []
for score in levels:
    pool = sorted(by_score[score], key=lambda x: SHA("hp_r2|" + x))
    picked.extend(pool[:quota[score]])
picked.sort(key=lambda x: SHA("hp_r2shuffle|" + x))
rows = [{"review_id": f"R{i:02d}", "query": entries[eid]["query"], "answer": entries[eid]["answer"],
         "reference_answer": entries[eid]["reference_answer"]} for i, eid in enumerate(picked, 1)]
(H / "hard_product_rater2_input.json").write_text(json.dumps({
    "note": f"难题集产品链第二位评估员复核包：{target} 条（25%）",
    "rubric": json.loads((W / "v8_joint2_key.json").read_text(encoding="utf-8"))["rubric"],
    "entries": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
(W / "hard_product_rater2_key.json").write_text(json.dumps({
    "mapping": [{"review_id": f"R{i:02d}", "entry_id": eid} for i, eid in enumerate(picked, 1)],
    "rater1_scores": {eid: rater1[eid]["score"] for eid in picked},
}, ensure_ascii=False, indent=1), encoding="utf-8")
print("rater2 target", target, "quota", {str(k): v for k, v in quota.items()})
