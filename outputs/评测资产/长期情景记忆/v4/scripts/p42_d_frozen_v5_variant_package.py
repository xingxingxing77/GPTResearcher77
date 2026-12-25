# -*- coding: utf-8 -*-
"""设计实验配对盲评包：变体配对答案打乱匿名 → 2 份包（两位评估员分摊）+ key。

rubric 与报告 37/38 逐字相同。输出：handoff/v5_variant_scoring_part{1,2}.json + work/frozen_v5_variant_key.json
"""
import hashlib
import io
import json
import random
import sqlite3
import sys
from collections import Counter
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
HANDOFF = ROOT / "outputs/评测资产/长期情景记忆/v4/dev/handoff"
DB = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"

RUBRIC = ("评分档位：1.0 完整回答（查询所需关键事实都在，且无明显冲突）；0.75 基本可用（关键事实基本都在，缺次要细节）；"
          "0.5 部分回答（只答了一部分/只有背景）；0.25 只沾边或有冲突；0 无关。"
          "记忆/回答中没有所问事实时，明确说“没有该信息”算缺失声明，不按编造扣分，但仍按回答问题程度打分。"
          "不要按回答长度评分。"
          "参考答案中'语料未提供 X'一类的缺失声明是数据集设计内信息（对应查询的 missing 标注），不算参考答案自身矛盾；"
          "reference_ok=no 仅用于参考答案内部自相矛盾、或内容与查询明显对不上、无法作为评分依据的情况。")

v5 = json.loads((WORK / "frozen_set_v5.json").read_text(encoding="utf-8"))
v5q = {q["id"]: q for q in v5["queries"]}
vd = json.loads((WORK / "frozen_v5_variant_deliver.json").read_text(encoding="utf-8"))
va = json.loads((WORK / "frozen_v5_variant_answers.json").read_text(encoding="utf-8"))

conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
summary = {r["id"][:8]: r["summary"] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
conn.close()

sha = hashlib.sha256((WORK / "frozen_set_v5.json").read_bytes()).hexdigest()
assert sha == json.loads((ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/frozen_set_v5_manifest.json").read_text(encoding="utf-8"))["sha256"]

items = []
skipped = []
for variant in ("B1", "B2", "B3"):
    for qid in vd["changed_vs_A"][variant]:
        rec = va.get(variant, {}).get(qid, {})
        if not rec.get("A") or not rec.get("V"):
            skipped.append(f"{variant}/{qid}")
            continue
        q = v5q[qid]
        ev = list(dict.fromkeys(q.get("evidence") or []))
        ref = "\n\n".join(summary.get(m, "") for m in ev) if ev else "（该查询没有标注证据）"
        for arm, text in (("A", rec["A"]), ("V", rec["V"])):
            items.append({"qid": qid, "variant": variant, "arm": arm, "query": q["q"], "answer": text,
                          "reference_answer": ref, "label": q["label"]})

random.seed(20261114)
random.shuffle(items)
rows, key = [], []
for i, it in enumerate(items, 1):
    eid = f"P{i:03d}"
    rows.append({"entry_id": eid, "query": it["query"], "answer": it["answer"], "reference_answer": it["reference_answer"]})
    key.append({"entry_id": eid, "qid": it["qid"], "variant": it["variant"], "arm": it["arm"], "label": it["label"]})

parts = 2
size = (len(rows) + parts - 1) // parts
for p in range(parts):
    sub = rows[p * size:(p + 1) * size]
    out = HANDOFF / f"v5_variant_scoring_part{p+1}.json"
    out.write_text(json.dumps({"note": f"v5 判定层设计实验配对盲评包 第 {p+1}/{parts} 部分（匿名打乱；arm=A 现状交付 / V 变体交付，评分员不可见）",
                               "rubric": RUBRIC, "entries": sub}, ensure_ascii=False, indent=1), encoding="utf-8")
    arms = [k["arm"] for e in sub for k in key if k["entry_id"] == e["entry_id"]]
    print(p + 1, len(sub), dict(Counter(arms)), out)

(WORK / "frozen_v5_variant_key.json").write_text(json.dumps({
    "note": "设计实验配对盲评 key（评分员不可见）。",
    "sha256": sha,
    "skipped_pairs": skipped,
    "key": key,
}, ensure_ascii=False, indent=1), encoding="utf-8")
print("total", len(rows), "entries; skipped:", skipped)
