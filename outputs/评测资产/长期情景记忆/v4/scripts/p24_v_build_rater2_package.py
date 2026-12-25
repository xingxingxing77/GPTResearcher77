# -*- coding: utf-8 -*-
"""Build rater2 stratified 25% review package for the 60-entry re-scoring round.

Stratified by rater1 score: all three strata sampled ~25% (0.5/0.25/0),
picked by fixed hash inside each stratum, then shuffled and anonymized.
"""
import hashlib
import json
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
HANDOFF = DEV / "handoff"
LOAD = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))
DUMP = lambda p, o: Path(p).write_text(json.dumps(o, ensure_ascii=False, indent=1), encoding="utf-8")
SHA = lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()

inp = LOAD(HANDOFF / "utility_scoring_p24_60_input.json")
entries = {e["entry_id"]: e for e in inp["entries"]}
rater1 = LOAD(HANDOFF / "utility_scores_p24_60_rater1.json")
r1 = {r["entry_id"]: r for r in rater1}
assert len(r1) == 60

by_score = {}
for eid, r in r1.items():
    by_score.setdefault(r["score"], []).append(eid)

# 目标 15 条 ≈ 25%，按分层等比
plan = {0.5: 7, 0.25: 6, 0.0: 2}
picked = []
for score, n in plan.items():
    pool = sorted(by_score.get(score, []))
    pool.sort(key=lambda x: SHA("p24r2|" + x))
    picked.extend(pool[:n])
assert len(picked) == 15, (len(picked), plan)

picked.sort(key=lambda x: SHA("p24r2shuffle|" + x))
rows = []
for i, eid in enumerate(picked, 1):
    e = entries[eid]
    rows.append({
        "review_id": f"M{i:02d}",
        "query": e["query"],
        "memory_text": e["memory_text"],
        "reference_answer": e["reference_answer"],
    })

DUMP(HANDOFF / "utility_scoring_p24_60_rater2_input.json", {
    "note": "60 条重评分的第二位评估员复核包：15 条（25%），按第一位分数分层抽样（0.5 抽 7、0.25 抽 6、0 抽 2），"
            "层内按固定哈希抽取后打乱匿名。不含 entry_id、第一位分数、证据标签。",
    "rubric": inp["rubric"],
    "entries": rows,
})
DUMP(DEV / "p24_60_rater2_key.json", {
    "mapping": [{"review_id": f"M{i:02d}", "entry_id": eid} for i, eid in enumerate(picked, 1)],
    "rater1_scores": {eid: r1[eid]["score"] for eid in picked},
})
print("picked 15:", picked)
