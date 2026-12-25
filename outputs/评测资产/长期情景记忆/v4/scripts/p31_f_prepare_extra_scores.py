# -*- coding: utf-8 -*-
"""扩写集合 vs 原集合的评分准备：只给“记忆文本变了的条目”重新评分，原文条目复用冻结集 v2 基线分。

额外包包含：
- 扩写集合返回中来自 7 条扩写记忆的条目（必须新评）；
- 返回中未在基线评分里的新原文条目（新评）；
- 5 条基线锚点（原文，隐藏；用于检查本轮评估员与基线评估员的尺度偏差，不计入 A/B）。
输出：handoff/utility_scoring_frozen_v2_enr_extra_input.json + frozen_v2_enr_extra_key.json
"""
import hashlib
import json
import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
FROZEN = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen"
WORK = FROZEN / "work"
DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
HANDOFF = DEV / "handoff"
SHA = lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()

frozen = json.loads((FROZEN / "frozen_set_v2.json").read_text(encoding="utf-8"))
qmap = {q["id"]: q for q in frozen["queries"]}
returns = json.loads((WORK / "frozen_v2_enr_s3_returns.json").read_text(encoding="utf-8"))["returns"]
key = json.loads((WORK / "frozen_v2_enr_scoring_key.json").read_text(encoding="utf-8"))
base_final = json.loads((WORK / "frozen_v2_final_scores.json").read_text(encoding="utf-8"))["rows"]
base_scores = {(r["qid"], r["memory_id"]): float(r["final_score"]) for r in base_final}
original = {m["memory_id"]: m["summary"] for m in json.loads((DEV / "memory_full_text.json").read_text(encoding="utf-8"))}
enriched = {m["memory_id"]: m["summary"] for m in json.loads((WORK / "write_side_enriched_summary.json").read_text(encoding="utf-8"))}
enriched_ids = {m["memory_id"] for m in json.loads((WORK / "write_side_enriched_summary.json").read_text(encoding="utf-8")) if m["enriched"]}
km = {(k["qid"], k["memory_id"]): k for k in key}

need, reused = [], 0
for qid, items in returns.items():
    q = qmap[qid]
    if q["label"] == "irrelevant":
        continue
    ev = list(dict.fromkeys(q.get("evidence") or []))
    reference = "\n\n".join(original[m] for m in ev) if ev else "（该查询没有标注证据）"
    for it in items:
        mid = it["memory_id"]
        pair = (qid, mid)
        if mid in enriched_ids:
            need.append({"kind": "enriched", "qid": qid, "memory_id": mid,
                         "query": q["q"], "memory_text": enriched[mid], "reference_answer": reference})
        elif pair in base_scores:
            reused += 1
        else:
            need.append({"kind": "new_original", "qid": qid, "memory_id": mid,
                         "query": q["q"], "memory_text": original[mid], "reference_answer": reference})

# 5 条锚点：基线里文本未变的条目，按哈希取
anchor_pool = [(qid, mid) for (qid, mid) in base_scores if mid not in enriched_ids]
anchor_pool.sort(key=lambda x: SHA(f"anchor|{x[0]}|{x[1]}"))
for qid, mid in anchor_pool[:5]:
    q = qmap[qid]
    ev = list(dict.fromkeys(q.get("evidence") or []))
    reference = "\n\n".join(original[m] for m in ev) if ev else "（该查询没有标注证据）"
    need.append({"kind": "anchor", "qid": qid, "memory_id": mid,
                 "query": q["q"], "memory_text": original[mid], "reference_answer": reference})

# 打乱匿名
need.sort(key=lambda x: SHA(f"enrextra|{x['kind']}|{x['qid']}|{x['memory_id']}"))
rows, keyrows = [], []
for i, x in enumerate(need, 1):
    eid = f"X{i:03d}"
    rows.append({"entry_id": eid, "query": x["query"], "memory_text": x["memory_text"],
                 "reference_answer": x["reference_answer"]})
    keyrows.append({"entry_id": eid, "kind": x["kind"], "qid": x["qid"],
                    "memory_id": x["memory_id"]})
(HANDOFF / "utility_scoring_frozen_v2_enr_extra_input.json").write_text(json.dumps({
    "note": "冻结集 v2 扩写集合 A/B 的额外评分包：扩写文本条目 + 新原文条目 + 5 条隐藏基线锚点；已打乱匿名。",
    "rubric": json.loads((HANDOFF / "utility_scoring_frozen_v2_input.json").read_text(encoding="utf-8"))["rubric"],
    "entries": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
(WORK / "frozen_v2_enr_extra_key.json").write_text(json.dumps({"mapping": keyrows}, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"enriched returns: {sum(len(v) for v in returns.values())}; reused old: {reused}; extra to score: {len(rows)}")
print("kinds:", {k: sum(1 for r in keyrows if r["kind"] == k) for k in ("enriched", "new_original", "anchor")})
