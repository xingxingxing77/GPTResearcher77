# -*- coding: utf-8 -*-
"""任务3：汇总 138 条 S3 最终返回，区分可复用旧分与需新评分的条目，构建增量盲评包。

复用规则：记忆文本未变 且 (查询,记忆) 已有最终分（p24 修复后 225 条 或 p18_p 全量 116 条）→ 复用；
扩写文本条目（7 条目标记忆）一律新评；其余新增条目新评。
"""
import hashlib
import json
import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/memory_eval_v4/dev"
HANDOFF = DEV / "handoff"
SHA = lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()

dev = json.loads((DEV / "dev_set_v2.json").read_text(encoding="utf-8"))
devq = {q["id"]: q for q in dev["queries"]}
scores = json.loads((DEV / "p26_enriched_rerank_scores_k20_10.json").read_text(encoding="utf-8"))
judge = json.loads((DEV / "p26_enriched_judge_result.json").read_text(encoding="utf-8"))
s3 = json.loads((DEV / "p26_enriched_s3_result.json").read_text(encoding="utf-8"))
s3map = {r["qid"]: r for r in s3["rows"]}
summary = {m["memory_id"]: m["summary"] for m in json.loads(
    (DEV / "memory_full_text.json").read_text(encoding="utf-8"))}
p26texts = json.loads((ROOT / "outputs/memory_eval_v4/frozen/work/p26_enriched_texts.json").read_text(encoding="utf-8"))["texts"]
enriched_full = {}
for mid8 in p26texts:
    for full_id in summary:
        if full_id.startswith(mid8):
            enriched_full[full_id] = p26texts[mid8]

fixes = json.loads((DEV / "p24_fix_work/reference_fixes.json").read_text(encoding="utf-8"))
fixed_ref = {f["qid"]: f["reference_after"] for f in fixes["fixes"]}
rubric = json.loads((HANDOFF / "utility_scoring_full200_input.json").read_text(encoding="utf-8"))["rubric"]

# 已有最终分索引：(qid, memory_id) -> (final_score, text_version)
old_scores = {}
for r in json.loads((DEV / "p24_empty225_final_scores_after_fix.json").read_text(encoding="utf-8"))["rows"]:
    old_scores[(r["qid"], r["memory_id"])] = (r["final_score"], "original")
for r in json.loads((DEV / "p18_p_full200_final_scores.json").read_text(encoding="utf-8"))["rows"]:
    old_scores.setdefault((r["qid"], r["memory_id"]), (r["final_score"], "original"))

# S3 最终返回
returns = {}
for row in judge["rows"]:
    qid = row["qid"]
    if row["empty"]:
        if qid in s3map and s3map[qid]["returned"]:
            returns[qid] = s3map[qid]["returned"]
        else:
            returns[qid] = []
    else:
        returns[qid] = row["returned"]

detail = {}
for qid, mems in returns.items():
    sm = scores.get(qid, {}).get("scores", {})
    ordered = sorted(sm.items(), key=lambda kv: (-kv[1], kv[0]))
    rank = {m: i + 1 for i, (m, _) in enumerate(ordered)}
    detail[qid] = [{"memory_id": m, "rerank_rank": rank.get(m)} for m in mems]

(DEV / "p26_enriched_s3_returns.json").write_text(json.dumps({
    "note": "任务3：扩写集合上 138 条相关查询的 S3 最终返回。",
    "returns": {qid: detail[qid] for qid in sorted(detail)},
}, ensure_ascii=False, indent=1), encoding="utf-8")

# 分诊：复用 vs 新评
reuse, need_score = {}, []
for qid, cands in detail.items():
    for c in cands:
        mid = c["memory_id"]
        pair = (qid, mid)
        if mid in enriched_full:
            need_score.append((qid, mid, c["rerank_rank"], "enriched_text"))
        elif pair in old_scores:
            reuse[pair] = old_scores[pair][0]
        else:
            need_score.append((qid, mid, c["rerank_rank"], "new_entry"))

print(f"返回条目总数: {sum(len(v) for v in detail.values())}")
print(f"复用旧分: {len(reuse)}；需新评: {len(need_score)}（扩写文本 {sum(1 for x in need_score if x[3]=='enriched_text')} + 新增 {sum(1 for x in need_score if x[3]=='new_entry')}）")
empty_now = [q for q, v in detail.items() if not v]
print(f"S3 后空返回: {len(empty_now)} 条: {sorted(empty_now)}")

# 增量盲评包（参考答案：12 条用修复版，其余用证据摘要拼接）
items = []
for qid, mid, rank, reason in need_score:
    q = devq[qid]
    ev = list(dict.fromkeys(q.get("evidence") or []))
    reference = fixed_ref.get(qid) or ("\n\n".join(summary[m] for m in ev) if ev else "（该查询没有标注证据）")
    items.append({"qid": qid, "memory_id": mid, "rerank_rank": rank, "reason": reason,
                  "query": q["q"], "memory_text": enriched_full.get(mid) or summary[mid],
                  "reference_answer": reference})

items.sort(key=lambda x: SHA(f"p26|{x['qid']}|{x['memory_id']}"))
rows, key = [], []
for i, item in enumerate(items, 1):
    eid = f"P{i:03d}"
    rows.append({"entry_id": eid, "query": item["query"], "memory_text": item["memory_text"],
                 "reference_answer": item["reference_answer"]})
    key.append({"entry_id": eid, "qid": item["qid"], "memory_id": item["memory_id"],
                "rerank_rank": item["rerank_rank"], "text_version": item["reason"],
                "is_evidence": item["memory_id"] in set(devq[item["qid"]].get("evidence") or [])})

rules2 = list(rubric["rules"]) + [
    "参考答案中'语料未提供 X'一类的缺失声明是数据集设计内信息（对应查询的 missing 标注），不算参考答案自身矛盾；"
    "reference_ok=no 仅用于参考答案内部自相矛盾、或内容与查询明显对不上、无法作为评分依据的情况。"
]
rubric2 = dict(rubric)
rubric2["rules"] = rules2
(HANDOFF / "utility_scoring_p26_input.json").write_text(json.dumps({
    "note": f"任务3增量盲评包：扩写集合 S3 返回中需要新评分的 {len(rows)} 条（扩写文本/新增条目）。已打乱匿名。",
    "rubric": rubric2,
    "entries": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
(DEV / "p26_scoring_key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"增量评分包 {len(rows)} 条 -> handoff/utility_scoring_p26_input.json")
