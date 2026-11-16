# -*- coding: utf-8 -*-
"""frozen_set_v4 S3 最终返回汇总 + 评分包构建（打乱匿名）。

输出：frozen_v4_s3_returns.json + handoff/utility_scoring_frozen_v4_input.json + frozen_v4_scoring_key.json
"""
import hashlib
import io
import json
import sqlite3
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
FROZEN = ROOT / "outputs/memory_eval_v4/frozen"
DEV = ROOT / "outputs/memory_eval_v4/dev"
HANDOFF = DEV / "handoff"
WORK = FROZEN / "work"
DB = ROOT / "outputs/memory_eval_v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"
SHA = lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()

v3 = json.loads((WORK / "frozen_set_v4.json").read_text(encoding="utf-8"))
v3q = {q["id"]: q for q in v3["queries"]}
scores = json.loads((WORK / "frozen_v4_rerank_scores_k20_10.json").read_text(encoding="utf-8"))
judge = json.loads((WORK / "frozen_v4_judge_result.json").read_text(encoding="utf-8"))
s3 = json.loads((WORK / "frozen_v4_s3_result.json").read_text(encoding="utf-8"))
conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
summary = {r["id"][:8]: r["summary"] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
conn.close()
rubric = json.loads((HANDOFF / "utility_scoring_full200_input.json").read_text(encoding="utf-8"))["rubric"]

s3map = {r["qid"]: r for r in s3["rows"]}
returns = {}
for row in judge["rows"]:
    qid = row["qid"]
    if row["empty"] and row["label"] != "irrelevant":
        returns[qid] = s3map.get(qid, {}).get("returned", [])
    else:
        returns[qid] = row["returned"]

detail = {}
for qid, mems in returns.items():
    sm = scores.get(qid, {}).get("scores", {})
    ordered = sorted(sm.items(), key=lambda kv: (-kv[1], kv[0]))
    rank = {m: i + 1 for i, (m, _) in enumerate(ordered)}
    detail[qid] = [{"memory_id": m, "rerank_rank": rank.get(m)} for m in mems]

n_entries = sum(len(v) for qid, v in detail.items() if v3q[qid]["label"] != "irrelevant")
n_entries_irr = sum(len(v) for qid, v in detail.items() if v3q[qid]["label"] == "irrelevant")
print(f"80 queries: relevant returned entries {n_entries}, irrelevant false recall entries {n_entries_irr}")

(WORK / "frozen_v4_s3_returns.json").write_text(json.dumps({
    "note": "v4 S3 最终返回（判定层放行；空返回相关查询用多数票选择，无多数则 top3 兜底）。",
    "returns": {qid: detail[qid] for qid in sorted(detail)},
}, ensure_ascii=False, indent=1), encoding="utf-8")

items = []
for qid in sorted(detail):
    q = v3q[qid]
    if q["label"] == "irrelevant":
        continue
    ev = list(dict.fromkeys(q.get("evidence") or []))
    reference = "\n\n".join(summary.get(m, "") for m in ev) if ev else "（该查询没有标注证据）"
    for c in detail[qid]:
        items.append({
            "qid": qid,
            "memory_id": c["memory_id"],
            "rerank_rank": c["rerank_rank"],
            "is_evidence": c["memory_id"] in set(ev),
            "query": q["q"],
            "memory_text": summary.get(c["memory_id"], ""),
            "reference_answer": reference,
        })

items.sort(key=lambda x: SHA(f"frozenv3|{x['qid']}|{x['memory_id']}"))
rows, key = [], []
for i, item in enumerate(items, 1):
    eid = f"W{i:03d}"
    rows.append({"entry_id": eid, "query": item["query"], "memory_text": item["memory_text"],
                 "reference_answer": item["reference_answer"]})
    key.append({"entry_id": eid, "qid": item["qid"], "memory_id": item["memory_id"],
                "rerank_rank": item["rerank_rank"], "is_evidence": item["is_evidence"]})

rules2 = list(rubric["rules"]) + [
    "参考答案中'语料未提供 X'一类的缺失声明是数据集设计内信息（对应查询的 missing 标注），不算参考答案自身矛盾；"
    "reference_ok=no 仅用于参考答案内部自相矛盾、或内容与查询明显对不上、无法作为评分依据的情况。"
]
rubric2 = dict(rubric)
rubric2["rules"] = rules2

(HANDOFF / "utility_scoring_frozen_v4_input.json").write_text(json.dumps({
    "note": f"冻结集 v4（SHA256 4b197be7…）S3 链路返回条目盲评包：{len(rows)} 条（仅直接/部分查询的返回条目；无关查询只在查询级计误召回）。已打乱匿名。",
    "rubric": rubric2,
    "entries": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
(WORK / "frozen_v4_scoring_key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"scoring package {len(rows)} entries -> handoff/utility_scoring_frozen_v4_input.json")
