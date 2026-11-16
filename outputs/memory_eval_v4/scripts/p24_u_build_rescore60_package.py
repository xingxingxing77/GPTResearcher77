# -*- coding: utf-8 -*-
"""Build the 60-entry blind re-scoring package after the 12 reference fixes.

12 fixed queries x top-5 rerank candidates (same candidate lists as the 225 round).
Reference answer = FIXED reference text (p24_fix_work/reference_fixes.json).
Deterministic shuffle with a new salt; opaque ids N001... Key file for analysis only.
"""
import hashlib
import json
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/memory_eval_v4/dev"
HANDOFF = DEV / "handoff"
WORK = DEV / "p24_fix_work"
LOAD = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))
DUMP = lambda p, o: Path(p).write_text(json.dumps(o, ensure_ascii=False, indent=1), encoding="utf-8")
SHA = lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()

fixes = LOAD(WORK / "reference_fixes.json")
fixed_ref = {f["qid"]: f["reference_after"] for f in fixes["fixes"]}
key225 = LOAD(DEV / "p18_r_empty225_key.json")
summary = {m["memory_id"]: m["summary"] for m in LOAD(DEV / "memory_full_text.json")}
dev = LOAD(DEV / "dev_set_v2.json")
devq = {q["id"]: q for q in dev["queries"]}
rubric = LOAD(HANDOFF / "utility_scoring_full200_input.json")["rubric"]

Q12 = list(fixed_ref.keys())
assert len(Q12) == 12, Q12

items = []
for row in key225:
    qid = row["qid"]
    if qid not in fixed_ref:
        continue
    ev = list(dict.fromkeys(devq[qid].get("evidence") or []))
    items.append({
        "qid": qid,
        "memory_id": row["memory_id"],
        "rerank_rank": row["rerank_rank"],
        "rerank_score": row["rerank_score"],
        "is_evidence": row["memory_id"] in set(ev),
        "query": devq[qid]["q"],
        "memory_text": summary[row["memory_id"]],
        "reference_answer": fixed_ref[qid],
    })

assert len(items) == 60, len(items)

items.sort(key=lambda x: SHA("p24rescore|" + x["qid"] + "|" + x["memory_id"]))
rows, key = [], []
for i, item in enumerate(items, 1):
    eid = f"N{i:03d}"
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

rubric2 = dict(rubric)
rubric2["rules"] = list(rubric["rules"]) + [
    "参考答案中'语料未提供 X'一类的缺失声明是数据集设计内信息（对应查询的 missing 标注），不算参考答案自身矛盾；"
    "reference_ok=no 仅用于参考答案内部自相矛盾、或内容与查询明显对不上、无法作为评分依据的情况。"
]

DUMP(HANDOFF / "utility_scoring_p24_60_input.json", {
    "note": "参考答案修复后重评分：12 条修复查询 × 重排前 5 候选，共 60 条，已打乱。"
            "不含查询编号/记忆编号/重排分/证据标签。参考答案为修复后版本（p24_fix_work/reference_fixes.json）。",
    "rubric": rubric2,
    "entries": rows,
})
DUMP(DEV / "p24_60_key.json", key)
print("entries:", len(rows), "->", HANDOFF / "utility_scoring_p24_60_input.json")
per_q = {}
for k in key:
    per_q[k["qid"]] = per_q.get(k["qid"], 0) + 1
print("per query:", per_q)
