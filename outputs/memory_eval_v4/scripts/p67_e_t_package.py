# -*- coding: utf-8 -*-
"""frozen_set_v8 盲评包构建：答案（匿名打乱）→ rater1 全量包（分 2 部分）+ key。

参考答案 = evidence 摘要拼接（v5 evidence 顺序）；rubric 与设计实验（报告 37）逐字相同。
输出：handoff/v8_t_answers_scoring_part{1,2}.json + work/frozen_v8_t_scoring_key.json
"""
import hashlib
import io
import json
import random
import sqlite3
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
WORK = ROOT / "outputs/memory_eval_v4/frozen/work"
HANDOFF = ROOT / "outputs/memory_eval_v4/dev/handoff"
DB = ROOT / "outputs/memory_eval_v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"

RUBRIC = ("评分档位：1.0 完整回答（查询所需关键事实都在，且无明显冲突）；0.75 基本可用（关键事实基本都在，缺次要细节）；"
          "0.5 部分回答（只答了一部分/只有背景）；0.25 只沾边或有冲突；0 无关。"
          "记忆/回答中没有所问事实时，明确说“没有该信息”算缺失声明，不按编造扣分，但仍按回答问题程度打分。"
          "不要按回答长度评分。"
          "参考答案中'语料未提供 X'一类的缺失声明是数据集设计内信息（对应查询的 missing 标注），不算参考答案自身矛盾；"
          "reference_ok=no 仅用于参考答案内部自相矛盾、或内容与查询明显对不上、无法作为评分依据的情况。")

v5 = json.loads((WORK / "frozen_set_v8.json").read_text(encoding="utf-8"))
v5q = {q["id"]: q for q in v5["queries"]}
answers = json.loads((WORK / "frozen_v8_t_answers.json").read_text(encoding="utf-8"))

conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
summary = {r["id"][:8]: r["summary"] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
conn.close()

sha = hashlib.sha256((WORK / "frozen_set_v8.json").read_bytes()).hexdigest()
expect = json.loads((ROOT / "outputs/memory_eval_v4/frozen/frozen_set_v8_manifest.json").read_text(encoding="utf-8"))["sha256"]
assert sha == expect, f"SHA256 mismatch {sha} != {expect}"

items = []
skipped = []
for qid, r in answers.items():
    q = v5q[qid]
    if q["label"] == "irrelevant":
        continue
    if not r.get("answer"):
        skipped.append(qid)
        continue
    ev = list(dict.fromkeys(q.get("evidence") or []))
    ref = "\n\n".join(summary.get(m, "") for m in ev) if ev else "（该查询没有标注证据）"
    items.append({"qid": qid, "label": q["label"], "query": r["query"], "answer": r["answer"],
                  "reference_answer": ref, "delivered": r["delivered"]})

random.seed(20261116)
random.shuffle(items)
rows, key = [], []
for i, it in enumerate(items, 1):
    eid = f"V{i:03d}"
    rows.append({"entry_id": eid, "query": it["query"], "answer": it["answer"], "reference_answer": it["reference_answer"]})
    key.append({"entry_id": eid, "qid": it["qid"], "label": it["label"], "delivered": it["delivered"]})

parts = 2
size = (len(rows) + parts - 1) // parts
for p in range(parts):
    sub = rows[p * size:(p + 1) * size]
    out = HANDOFF / f"v8_t_answers_scoring_part{p+1}.json"
    out.write_text(json.dumps({"note": f"frozen_set_v8（SHA256 {sha[:16]}…）答案盲评包 第 {p+1}/{parts} 部分（已打乱匿名；评分员只依据查询、回答与参考答案打分）",
                               "rubric": RUBRIC, "entries": sub}, ensure_ascii=False, indent=1), encoding="utf-8")
    labels = [k["label"] for e in sub for k in key if k["entry_id"] == e["entry_id"]]
    print(p + 1, len(sub), dict(__import__("collections").Counter(labels)), out)

(WORK / "frozen_v8_t_scoring_key.json").write_text(json.dumps({
    "note": "v8 处理臂答案盲评 key：entry_id → qid/label/交付记忆。评分员不可见。",
    "frozen_sha256": sha,
    "skipped_no_answer_qids": skipped,
    "key": key,
}, ensure_ascii=False, indent=1), encoding="utf-8")
print("total", len(rows), "entries; skipped(no answer):", skipped)
