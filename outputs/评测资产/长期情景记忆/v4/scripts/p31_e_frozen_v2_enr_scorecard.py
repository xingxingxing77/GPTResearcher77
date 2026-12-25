# -*- coding: utf-8 -*-
"""冻结集 S3 最终返回汇总 + 评分包构建（打乱匿名）。

参考答案构造与开发集同构：证据记忆摘要拼接（直接/部分查询）；无关查询不评分（只在查询级计误召回）。
输出：frozen_v2_enr_s3_returns.json + handoff/utility_scoring_frozen_v2_enr_input.json + frozen_v2_enr_scoring_key.json
"""
import hashlib
import json
import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
FROZEN = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen"
DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
HANDOFF = DEV / "handoff"
WORK = FROZEN / "work"
SHA = lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()

frozen = json.loads((FROZEN / "frozen_set_v2.json").read_text(encoding="utf-8"))
frozenq = {q["id"]: q for q in frozen["queries"]}
scores = json.loads((WORK / "frozen_v2_enr_rerank_scores_k20_10.json").read_text(encoding="utf-8"))
judge = json.loads((WORK / "frozen_v2_enr_judge_result.json").read_text(encoding="utf-8"))
s3 = json.loads((WORK / "frozen_v2_enr_s3_result.json").read_text(encoding="utf-8"))
summary_key = {m["memory_id"]: m["summary"] for m in json.loads(
    (DEV / "memory_full_text.json").read_text(encoding="utf-8"))}
summary_text = {m["memory_id"]: m["summary"] for m in json.loads(
    (WORK / "write_side_enriched_summary.json").read_text(encoding="utf-8"))}
rubric = json.loads((HANDOFF / "utility_scoring_full200_input.json").read_text(encoding="utf-8"))["rubric"]

s3map = {r["qid"]: r for r in s3["rows"]}
returns = {}
for row in judge["rows"]:
    qid = row["qid"]
    if row["empty"] and row["label"] != "irrelevant":
        returns[qid] = s3map[qid]["returned"]
    else:
        returns[qid] = row["returned"]

# 返回明细（含重排名次）
detail = {}
for qid, mems in returns.items():
    sm = scores[qid].get("scores", {})
    ordered = sorted(sm.items(), key=lambda kv: (-kv[1], kv[0]))
    rank = {m: i + 1 for i, (m, _) in enumerate(ordered)}
    detail[qid] = [{"memory_id": m, "rerank_rank": rank.get(m)} for m in mems]

n_entries = sum(len(v) for qid, v in detail.items() if frozenq[qid]["label"] != "irrelevant")
n_entries_irr = sum(len(v) for qid, v in detail.items() if frozenq[qid]["label"] == "irrelevant")
print(f"80 条：相关查询返回条目 {n_entries}，无关查询误召回条目 {n_entries_irr}")

(WORK / "frozen_v2_enr_s3_returns.json").write_text(json.dumps({
    "note": "冻结集 S3 最终返回（判定层放行；空返回相关查询用多数票选择，无多数则 top3 兜底）。",
    "returns": {qid: detail[qid] for qid in sorted(detail)},
}, ensure_ascii=False, indent=1), encoding="utf-8")

# 评分包：只评相关查询的返回条目
items = []
for qid in sorted(detail):
    q = frozenq[qid]
    if q["label"] == "irrelevant":
        continue
    ev = list(dict.fromkeys(q.get("evidence") or []))
    reference = "\n\n".join(summary_key[m] for m in ev) if ev else "（该查询没有标注证据）"
    for c in detail[qid]:
        items.append({
            "qid": qid,
            "memory_id": c["memory_id"],
            "rerank_rank": c["rerank_rank"],
            "is_evidence": c["memory_id"] in set(ev),
            "query": q["q"],
            "memory_text": summary_text[c["memory_id"]],
            "reference_answer": reference,
        })

items.sort(key=lambda x: SHA(f"frozen|{x['qid']}|{x['memory_id']}"))
rows, key = [], []
for i, item in enumerate(items, 1):
    eid = f"Z{i:03d}"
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

(HANDOFF / "utility_scoring_frozen_v2_enr_input.json").write_text(json.dumps({
    "note": "冻结集 v1（SHA256 a430c98e…f2dd20）S3 链路返回条目盲评包："
            f"{len(rows)} 条（仅直接/部分查询的返回条目；无关查询只在查询级计误召回）。已打乱匿名。",
    "rubric": rubric2,
    "entries": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
(WORK / "frozen_v2_enr_scoring_key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"评分包 {len(rows)} 条 -> handoff/utility_scoring_frozen_v2_enr_input.json")
