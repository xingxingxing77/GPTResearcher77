# -*- coding: utf-8 -*-
"""合并 60 条两位评分员分数，找分歧 ≥0.25，生成裁定包。"""
import hashlib
import json
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/memory_eval_v4/dev"
HANDOFF = DEV / "handoff"
LOAD = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))
DUMP = lambda p, o: Path(p).write_text(json.dumps(o, ensure_ascii=False, indent=1), encoding="utf-8")
SHA = lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()

inp = LOAD(HANDOFF / "utility_scoring_p24_60_input.json")
entries = {e["entry_id"]: e for e in inp["entries"]}
rater1 = {r["entry_id"]: r for r in LOAD(HANDOFF / "utility_scores_p24_60_rater1.json")}
rater2_raw = LOAD(HANDOFF / "utility_scores_p24_60_rater2.json")
r2key = LOAD(DEV / "p24_60_rater2_key.json")
r2map = {m["review_id"]: m["entry_id"] for m in r2key["mapping"]}
rater2 = {r2map[r["review_id"]]: r for r in rater2_raw}

disputes = []
for eid, r2 in rater2.items():
    s1, s2 = rater1[eid]["score"], r2["score"]
    if abs(s1 - s2) >= 0.25:
        disputes.append(eid)

print("复核 15 条，分歧 ≥0.25 的:", len(disputes), disputes)
for eid in disputes:
    print(f"  {eid}: r1={rater1[eid]['score']} r2={rater2[eid]['score']} | r1: {rater1[eid]['reason'][:60]} | r2: {rater2[eid]['reason'][:60]}")

# 一致条目直接用一致分；分歧条目等裁定
agree = {eid: rater1[eid]["score"] for eid in rater2 if eid not in disputes}
DUMP(DEV / "p24_60_merge_status.json", {
    "note": "60 条重评分合并状态：一致条目直接取一致分；分歧条目待第三人裁定。",
    "agree": {eid: {"score": s, "r1": rater1[eid]["score"], "r2": rater2[eid]["score"]} for eid, s in agree.items()},
    "disputes": disputes,
})

# 裁定包（匿名：只给查询/记忆/参考/两人分数与理由）
rows = []
for i, eid in enumerate(sorted(disputes, key=lambda x: SHA("p24adj|" + x)), 1):
    e = entries[eid]
    rows.append({
        "case_id": f"A{i:02d}",
        "query": e["query"],
        "memory_text": e["memory_text"],
        "reference_answer": e["reference_answer"],
        "rater1": {"score": rater1[eid]["score"], "reason": rater1[eid]["reason"]},
        "rater2": {"score": rater2[eid]["score"], "reason": rater2[eid]["reason"]},
    })
DUMP(HANDOFF / "adjudication_p24_60_input.json", {
    "note": "60 条重评分的分歧裁定包：两位评估员分差 ≥0.25 的条目，匿名后交第三人。裁定给 final_score 与 final_reason。",
    "entries": rows,
})
DUMP(DEV / "p24_60_adjudication_key.json", {
    "mapping": [{"case_id": r["case_id"], "entry_id": eid} for r, eid in
                zip(rows, sorted(disputes, key=lambda x: SHA("p24adj|" + x)))]
})
print("裁定包:", len(rows), "条 ->", HANDOFF / "adjudication_p24_60_input.json")
