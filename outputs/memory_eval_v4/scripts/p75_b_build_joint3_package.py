# -*- coding: utf-8 -*-
"""联合盲评 v3：控制 220 + 处理 v3 220 + 16 条 W1 锚点（8 包内 + 8 额外），456 条。"""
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
W = ROOT / "outputs/memory_eval_v4/frozen/work"
H = ROOT / "outputs/memory_eval_v4/dev/handoff"
DB = ROOT / "outputs/memory_eval_v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"
PARTS = 4
SEED = 20261118

v = json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))
vq = {q["id"]: q for q in v["queries"]}
ctrl = json.loads((W / "frozen_v8_answers.json").read_text(encoding="utf-8"))
treat = json.loads((W / "frozen_v8_t3_answers.json").read_text(encoding="utf-8"))
conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
summary = {r["id"][:8]: r["summary"] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
conn.close()
rubric = json.loads((W / "v8_joint2_key.json").read_text(encoding="utf-8"))["rubric"]

items = []
for qid in sorted(vq):
    q = vq[qid]
    if q["label"] == "irrelevant" or qid not in ctrl or qid not in treat:
        continue
    ev = list(dict.fromkeys(q.get("evidence") or []))
    ref = "\n\n".join(summary.get(m, "") for m in ev) if ev else "（该查询没有标注证据）"
    for arm, ans in (("control", ctrl[qid]), ("treatment", treat[qid])):
        if ans.get("answer"):
            items.append({"arm": arm, "qid": qid, "label": q["label"], "query": q["q"],
                          "answer": ans["answer"], "reference_answer": ref})

# 16 anchors: 8 from joint2 + 8 from calib extra
j2key = json.loads((W / "v8_joint2_key.json").read_text(encoding="utf-8"))
j2entries = {}
for p in (1, 2, 3, 4):
    for e in json.loads((H / f"v8_joint2_part{p}.json").read_text(encoding="utf-8"))["entries"]:
        j2entries[e["entry_id"]] = e
anchors = []
for k in j2key["key"]:
    if k["arm"] == "anchor":
        e = j2entries[k["entry_id"]]
        anchors.append((k["qid"], k["label"], k["known_score"], e))
extra = json.loads((H / "v8_calib_extra.json").read_text(encoding="utf-8"))["entries"]
extra_key = {k["entry_id"]: k for k in json.loads((W / "v8_calib_extra_key.json").read_text(encoding="utf-8"))["key"]}
for e in extra:
    k = extra_key[e["entry_id"]]
    anchors.append((k["qid"], "anchor", k["known_score"], e))
assert len(anchors) == 16, len(anchors)
assert len({a[0] for a in anchors}) == 16, "anchor qid duplicate"
for qid, label, known, e in anchors:
    items.append({"arm": "anchor", "qid": qid, "label": label, "known_score": known,
                  "query": e["query"], "answer": e["answer"], "reference_answer": e["reference_answer"]})

random.Random(SEED).shuffle(items)
rows, key = [], []
for i, it in enumerate(items, 1):
    eid = f"T{i:03d}"
    rows.append({"entry_id": eid, "query": it["query"], "answer": it["answer"],
                 "reference_answer": it["reference_answer"]})
    key.append({"entry_id": eid, "arm": it["arm"], "qid": it["qid"], "label": it["label"],
                "known_score": it.get("known_score"), "position": i})
size = (len(rows) + PARTS - 1) // PARTS
for p in range(PARTS):
    sub = rows[p * size:(p + 1) * size]
    (H / f"v8_joint3_part{p+1}.json").write_text(json.dumps({
        "note": f"v8 联合盲评 v3 第 {p+1}/{PARTS} 部分（控制/处理/16 锚点已打乱匿名）",
        "rubric": rubric, "entries": sub,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(p + 1, len(sub))
(W / "v8_joint3_key.json").write_text(json.dumps({
    "note": "联合盲评 v3 key：控制/处理/16 锚点。",
    "seed": SEED, "rubric": rubric,
    "counts": dict(Counter(k["arm"] for k in key)),
    "anchors": [k for k in key if k["arm"] == "anchor"],
    "key": key,
}, ensure_ascii=False, indent=1), encoding="utf-8")
print("total", len(rows), "counts", Counter(k["arm"] for k in key))
