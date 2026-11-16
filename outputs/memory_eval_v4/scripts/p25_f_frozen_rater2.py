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

inp = json.loads((HANDOFF / "utility_scoring_frozen_input.json").read_text(encoding="utf-8"))
entries = {e["entry_id"]: e for e in inp["entries"]}
rater1 = json.loads((HANDOFF / "utility_scores_frozen_rater1.json").read_text(encoding="utf-8"))
r1 = {r["entry_id"]: r for r in rater1}
assert len(r1) == 68

from collections import defaultdict
by_score = defaultdict(list)
for eid, r in r1.items():
    by_score[r["score"]].append(eid)

plan = {1.0: 8, 0.75: 2, 0.5: 6, 0.25: 1, 0.0: 0}
picked = []
for score in (0.25, 0.5, 0.75, 1.0, 0.0):
    pool = sorted(by_score.get(score, []))
    pool.sort(key=lambda x: SHA("fzr2|" + x))
    picked.extend(pool[:plan.get(score, 0)])
assert len(picked) == 17, len(picked)
picked.sort(key=lambda x: SHA("fzr2shuffle|" + x))

rows = []
for i, eid in enumerate(picked, 1):
    e = entries[eid]
    rows.append({"review_id": f"G{i:02d}", "query": e["query"], "memory_text": e["memory_text"],
                 "reference_answer": e["reference_answer"]})

(HANDOFF / "utility_scoring_frozen_rater2_input.json").write_text(json.dumps({
    "note": "冻结集 68 条的第一位评估员复核包：17 条（25%），分层抽样（1.0 抽 8、0.75 抽 2、0.5 抽 6、0.25 抽 1），打乱匿名。",
    "rubric": inp["rubric"],
    "entries": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
(WORK / "frozen_rater2_key.json").write_text(json.dumps({
    "mapping": [{"review_id": f"G{i:02d}", "entry_id": eid} for i, eid in enumerate(picked, 1)],
    "rater1_scores": {eid: r1[eid]["score"] for eid in picked},
}, ensure_ascii=False, indent=1), encoding="utf-8")
print("picked 17:", picked)
