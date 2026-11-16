# -*- coding: utf-8 -*-
"""Build the 225-entry blind package for the partial-return comparison experiment.

45 empty-return relevant queries x top-5 rerank candidates. Reference answer = official
evidence summary (same ruler as report 20). No qid/memory_id/rerank score/evidence label
in the rater package; the key file is for analysis only.
"""
import hashlib
import json
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/memory_eval_v4/dev"
HANDOFF = DEV / "handoff"
LOAD = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))
DUMP = lambda p, o: Path(p).write_text(json.dumps(o, ensure_ascii=False, indent=1), encoding="utf-8")
SHA = lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()

dev = LOAD(DEV / "dev_set_v2.json")
devq = {q["id"]: q for q in dev["queries"]}
scores = LOAD(DEV / "rerank_scores_k20_10.json")
summary = {m["memory_id"]: m["summary"] for m in LOAD(DEV / "memory_full_text.json")}
full200_key = LOAD(DEV / "p18_n_full200_key.json")
nonempty_qids = {k["qid"] for k in full200_key}
full200_rubric = LOAD(HANDOFF / "utility_scoring_full200_input.json")["rubric"]

empty = [q for q in dev["queries"]
         if q["label"] in ("direct", "partial") and q.get("label_status") != "disputed"
         and q["id"] not in nonempty_qids]

items = []
for q in empty:
    qid = q["id"]
    ev = list(dict.fromkeys(q.get("evidence") or []))
    reference = "\n\n".join(summary[m] for m in ev) if ev else "（该查询没有标注官方证据）"
    ordered = sorted(scores[qid].get("scores", {}).items(), key=lambda kv: (-kv[1], kv[0]))
    for rank, (mid, score) in enumerate(ordered[:5], 1):
        items.append({
            "qid": qid,
            "memory_id": mid,
            "rerank_rank": rank,
            "rerank_score": round(score, 4),
            "is_evidence": mid in set(ev),
            "query": q["q"],
            "memory_text": summary[mid],
            "reference_answer": reference,
        })

# deterministic shuffle, then assign opaque ids
items.sort(key=lambda x: SHA(f"{x['qid']}|{x['memory_id']}"))
rows, key = [], []
for i, item in enumerate(items, 1):
    eid = f"E{i:03d}"
    rows.append({
        "entry_id": eid,
        "query": item["query"],
        "memory_text": item["memory_text"],
        "reference_answer": item["reference_answer"],
    })
    key.append({
        "entry_id": eid,
        "qid": item["qid"],
        "memory_id": item["memory_id"],
        "rerank_rank": item["rerank_rank"],
        "rerank_score": item["rerank_score"],
        "is_evidence": item["is_evidence"],
    })

assert len(rows) == len(empty) * 5, (len(rows), len(empty))
DUMP(HANDOFF / "utility_scoring_empty225_input.json", {
    "note": "部分返回策略对比实验：45 条空返回查询 × 重排前 5 候选，共 225 条，已打乱。"
            "不含查询编号/记忆编号/重排分/证据标签/策略。评分标准以 rubric 为准。",
    "rubric": full200_rubric,
    "entries": rows,
})
DUMP(DEV / "p18_r_empty225_key.json", key)

meta = {
    "queries": len(empty),
    "entries": len(rows),
    "by_label": {lab: sum(1 for q in empty if q["label"] == lab) for lab in ("direct", "partial")},
    "queries_with_evidence_in_top5": sum(
        1 for q in empty
        if any(k["is_evidence"] for k in key if k["qid"] == q["id"])
    ),
    "evidence_not_in_top5": [
        q["id"] for q in empty
        if not any(k["is_evidence"] for k in key if k["qid"] == q["id"])
    ],
}
DUMP(DEV / "p18_r_empty225_meta.json", meta)

print(json.dumps(meta, ensure_ascii=False, indent=1))
print("package entries:", len(rows), "| key:", len(key))
