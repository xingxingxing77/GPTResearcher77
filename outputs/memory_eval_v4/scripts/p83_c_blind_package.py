# -*- coding: utf-8 -*-
"""独立盲出题：生成匿名盲评包、对照键、rater2 输入。

输入：blind_set_mapping.json、blind_product_answers.json
输出（dev/handoff/）：
- 独立盲出题-评分包-part{1,2}.json
- 独立盲出题-评分包-rater2输入.json
- 独立盲出题-答案对照键.json
- 独立盲出题-评分包-rater2对照键.json
- 独立盲出题-空返回与无覆盖审计.json
"""
import hashlib
import io
import json
import random
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
ROOT = Path(r"E:\GPT Researcher")
WORK = ROOT / "outputs/memory_eval_v4/frozen/work"
HANDOFF = ROOT / "outputs/memory_eval_v4/dev/handoff"
SET = ROOT / "outputs/memory_eval_v4/human_questions/独立盲出题-2026-11-18.json"

SEED = 20261118
RUBRIC = ("评分档位：1.0 完整回答（查询所需关键事实都在，且无明显冲突）；0.75 基本可用（关键事实基本都在，缺次要细节）；"
          "0.5 部分回答（只答了一部分/只有背景）；0.25 只沾边或有冲突；0 无关。"
          "记忆/回答中没有所问事实时，明确说“没有该信息”算缺失声明，不按编造扣分，但仍按回答问题程度打分。"
          "不要按回答长度评分。参考回答中“库内未提供 X”一类的缺失声明是数据集设计内信息，不算参考答案自身矛盾；"
          "reference_ok=no 仅用于参考答案内部自相矛盾、或内容与查询明显对不上、无法作为评分依据的情况。")

doc = json.loads(SET.read_text(encoding="utf-8"))
questions = {q["id"]: q for q in doc["questions"]}
mapping = {m["id"]: m for m in json.loads((WORK / "blind_set_mapping.json").read_text(encoding="utf-8"))["items"]}
answers = {a["id"]: a for a in json.loads((WORK / "blind_product_answers.json").read_text(encoding="utf-8"))["items"]}

summaries = {}
import sqlite3
conn = sqlite3.connect(ROOT / "outputs/memory_eval_v4/data_gap_expanded2/mem_v3_expanded2.sqlite3")
conn.row_factory = sqlite3.Row
for r in conn.execute("SELECT id, summary FROM episodic_memories"):
    summaries[r["id"][:8]] = r["summary"]
conn.close()


def normalize_id(value):
    return str(value or "").strip().strip("[]").strip()[:8]


def final_stage(item):
    stage2 = item.get("stage2")
    if isinstance(stage2, dict) and stage2.get("coverage"):
        return stage2
    return item.get("stage1") or {}


def reference_for(item):
    final = final_stage(item)
    ev = []
    seen = set()
    for e in final.get("evidence", []) or []:
        mid = normalize_id(e.get("memory_id"))
        if mid in summaries and mid not in seen:
            seen.add(mid)
            ev.append((mid, e.get("quote", "")))
    parts = ["【库内可答要点】"]
    covered = final.get("covered_points") or []
    if covered:
        parts.extend("- " + p for p in covered)
    else:
        parts.append("- （无）")
    parts.append("\n【库内证据摘要】")
    if ev:
        for mid, quote in ev[:3]:
            parts.append(f"[{mid}] {summaries[mid][:800]}")
            if quote and quote not in summaries[mid]:
                parts.append("原文：" + quote)
    else:
        parts.append("（映射未给出库内证据摘要）")
    missing = [m for m in (item.get("missing_points") or []) if m]
    if item.get("coverage") == "partial" and missing:
        parts.append("\n【库内未提供】")
        parts.extend("- " + m for m in missing)
    return "\n".join(parts)


rows = []
audit = {"empty_returns": [], "none_coverage": [], "mapping_missing_evidence": []}
for qid, item in sorted(mapping.items()):
    ans = answers.get(qid, {})
    q = questions[qid]
    delivered = [d[:8] for d in (ans.get("delivered") or [])]
    empty = not ans.get("answer")
    if item.get("coverage") == "none":
        answer_text = ans.get("answer", "") or ""
        audit["none_coverage"].append({
            "id": qid, "query": q["question"], "delivered": delivered,
            "answer": answer_text,
            "nonempty_delivery": bool(delivered),
            "explicit_missing": any(k in answer_text for k in ("没有", "无法", "未涉及", "未提供")),
        })
        continue
    if item.get("coverage") not in ("direct_single", "direct_multi", "partial"):
        audit["mapping_missing_evidence"].append({"id": qid, "coverage": item.get("coverage")})
        continue
    if empty:
        audit["empty_returns"].append({
            "id": qid, "coverage": item.get("coverage"), "block": item.get("block"),
            "delivered": delivered, "query": q["question"],
        })
        continue
    rows.append({
        "qid": qid,
        "author_type": q["type"],
        "block": item.get("block"),
        "coverage": item.get("coverage"),
        "query": q["question"],
        "answer": ans.get("answer", ""),
        "reference_answer": reference_for(item),
        "evidence_ids": [normalize_id(m) for m in (item.get("evidence_ids") or [])],
        "delivered": delivered,
        "fail_open": any(
            e.get("event") == "memory.error" and e.get("stage") == "recall.llm_gate"
            for e in (ans.get("trace") or [])
        ),
    })

rng = random.Random(SEED)
rng.shuffle(rows)
for i, row in enumerate(rows, 1):
    row["entry_id"] = f"HR{i:03d}"

parts = 2
size = (len(rows) + parts - 1) // parts
for p in range(parts):
    sub = rows[p * size:(p + 1) * size]
    (HANDOFF / f"独立盲出题-评分包-part{p+1}.json").write_text(json.dumps({
        "note": f"独立盲出题 30 条 评分包 第 {p+1}/{parts} 部分（匿名打乱；作者为独立代理，非真人）",
        "rubric": RUBRIC,
        "entries": [{"entry_id": r["entry_id"], "query": r["query"],
                     "answer": r["answer"], "reference_answer": r["reference_answer"]} for r in sub],
    }, ensure_ascii=False, indent=1), encoding="utf-8")

key = [{"entry_id": r["entry_id"], "qid": r["qid"], "author_type": r["author_type"],
        "block": r["block"], "coverage": r["coverage"], "fail_open": r["fail_open"],
        "evidence_ids": r["evidence_ids"], "delivered": r["delivered"]} for r in rows]
(HANDOFF / "独立盲出题-答案对照键.json").write_text(json.dumps({
    "set_sha256": "671be4c227fdf73183485fba46d498935938b2c4c4375bba8e7eac9205b9ddfe",
    "note": "评分完成前不要交给评估员。",
    "key": key,
}, ensure_ascii=False, indent=1), encoding="utf-8")

# rater2：固定种子抽 8 条
r2_rows = random.Random(SEED + 1).sample(rows, min(8, len(rows)))
r2_input = []
r2_key = []
for i, r in enumerate(r2_rows, 1):
    review_id = f"RR{i:02d}"
    r2_input.append({"review_id": review_id, "query": r["query"],
                     "answer": r["answer"], "reference_answer": r["reference_answer"]})
    r2_key.append({"review_id": review_id, "entry_id": r["entry_id"]})
(HANDOFF / "独立盲出题-评分包-rater2输入.json").write_text(json.dumps({
    "note": "第二位评估员复核全部 8 条（评分样本只有 8 条），评分口径与 part1/part2 相同。",
    "rubric": RUBRIC, "entries": r2_input,
}, ensure_ascii=False, indent=1), encoding="utf-8")
(HANDOFF / "独立盲出题-评分包-rater2对照键.json").write_text(json.dumps({
    "note": "评分完成前不要交给评估员。", "mapping": r2_key,
}, ensure_ascii=False, indent=1), encoding="utf-8")

(HANDOFF / "独立盲出题-空返回与无覆盖审计.json").write_text(json.dumps(audit, ensure_ascii=False, indent=1), encoding="utf-8")

print("scored entries", len(rows), "parts", [min(size, len(rows) - p * size) for p in range(parts)])
print("empty_returns", len(audit["empty_returns"]), "none_coverage", len(audit["none_coverage"]))
print("package sha", hashlib.sha256((HANDOFF / "独立盲出题-评分包-part1.json").read_bytes()).hexdigest()[:16])
