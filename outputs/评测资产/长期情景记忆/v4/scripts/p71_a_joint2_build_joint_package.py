# -*- coding: utf-8 -*-
"""plan/29 后续：联合盲评包（控制臂 + 处理臂 + 8 条 W1 锚点）。

448 条 = 220 对 v8 答案（控制/处理各 220）+ 8 条 W1 已知分锚点；固定种子打乱，
分 4 包供 rater1 全量；key 记录 arm/qid/label/锚点已知分，评分员不可见。
输出：dev/handoff/v8_joint2_part{1..4}.json + frozen/work/v8_joint2_key.json
"""
import hashlib
import io
import json
import random
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
H = ROOT / "outputs/评测资产/长期情景记忆/v4/dev/handoff"
DB = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"
PARTS = 4
SEED = 20261117

v = json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))
vq = {q["id"]: q for q in v["queries"]}
ctrl = json.loads((W / "frozen_v8_answers.json").read_text(encoding="utf-8"))
treat = json.loads((W / "frozen_v8_t2_answers.json").read_text(encoding="utf-8"))
conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
summary = {r["id"][:8]: r["summary"] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
conn.close()

RUBRIC = ("评分档位：1.0 完整回答（查询所需关键事实都在，且无明显冲突）；0.75 基本可用（关键事实基本都在，缺次要细节）；"
          "0.5 部分回答（只答了一部分/只有背景）；0.25 只沾边或有冲突；0 无关。"
          "记忆/回答中没有所问事实时，明确说“没有该信息”算缺失声明，不按编造扣分，但仍按回答问题程度打分。"
          "不要按回答长度评分。"
          "参考答案中'语料未提供 X'一类的缺失声明是数据集设计内信息，不算参考答案自身矛盾；"
          "reference_ok=no 仅用于参考答案内部自相矛盾、或内容与查询明显对不上、无法作为评分依据的情况。")

items = []
for qid in sorted(vq):
    q = vq[qid]
    if q["label"] == "irrelevant":
        continue
    if qid not in ctrl or qid not in treat:
        continue
    ev = list(dict.fromkeys(q.get("evidence") or []))
    ref = "\n\n".join(summary.get(m, "") for m in ev) if ev else "（该查询没有标注证据）"
    for arm, ans in (("control", ctrl[qid]), ("treatment", treat[qid])):
        if not ans.get("answer"):
            continue
        items.append({"arm": arm, "qid": qid, "label": q["label"], "query": q["q"],
                      "answer": ans["answer"], "reference_answer": ref})

# W1 锚点：8 条，按已知分分层
w1_entries = {}
for p in (1, 2):
    for e in json.loads((H / f"w1_answers_scoring_part{p}.json").read_text(encoding="utf-8"))["entries"]:
        w1_entries[e["entry_id"]] = e
w1_key = {k["entry_id"]: k for k in json.loads((W / "frozen_w1_scoring_key.json").read_text(encoding="utf-8"))["key"]}
w1_scores = {r["qid"]: r["final_score"] for r in json.loads((W / "frozen_w1_final_scores.json").read_text(encoding="utf-8"))["rows"]}
by_score = defaultdict(list)
for eid, k in w1_key.items():
    sc = w1_scores.get(k["qid"])
    if sc is not None and eid in w1_entries:
        by_score[float(sc)].append(eid)
quotas = {1.0: 3, 0.75: 2, 0.5: 2, 0.25: 1}
anchors = []
for sc, quota in quotas.items():
    pool = sorted(by_score.get(sc, []), key=lambda x: hashlib.sha1(("joint|" + x).encode()).hexdigest())
    anchors.extend((sc, eid) for eid in pool[:quota])
if len(anchors) < 8:
    for sc in sorted(by_score, reverse=True):
        for eid in sorted(by_score[sc], key=lambda x: hashlib.sha1(("joint|" + x).encode()).hexdigest()):
            if (sc, eid) not in anchors:
                anchors.append((sc, eid))
            if len(anchors) == 8:
                break
        if len(anchors) == 8:
            break
assert len(anchors) == 8, len(anchors)
for sc, eid in anchors:
    e = w1_entries[eid]
    items.append({"arm": "anchor", "qid": w1_key[eid]["qid"], "label": w1_key[eid]["label"],
                  "known_score": sc, "query": e["query"], "answer": e["answer"],
                  "reference_answer": e["reference_answer"]})

random.Random(SEED).shuffle(items)
key = []
rows = []
for i, it in enumerate(items, 1):
    eid = f"J{i:03d}"
    rows.append({"entry_id": eid, "query": it["query"], "answer": it["answer"],
                 "reference_answer": it["reference_answer"]})
    key.append({"entry_id": eid, "arm": it["arm"], "qid": it["qid"], "label": it["label"],
                "known_score": it.get("known_score"), "position": i})

size = (len(rows) + PARTS - 1) // PARTS
for p in range(PARTS):
    sub = rows[p * size:(p + 1) * size]
    (H / f"v8_joint2_part{p+1}.json").write_text(json.dumps({
        "note": f"v8 联合盲评包 第 {p+1}/{PARTS} 部分（控制/处理/锚点已打乱匿名；评分员只依据查询、回答与参考答案打分）",
        "rubric": RUBRIC, "entries": sub,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(p + 1, len(sub))

(W / "v8_joint2_key.json").write_text(json.dumps({
    "note": "联合盲评 key：entry_id → arm（control/treatment/anchor）/qid/label/锚点已知分/位置。评分员不可见。",
    "seed": SEED, "rubric": RUBRIC,
    "counts": {"total": len(rows), "control": sum(1 for k in key if k["arm"] == "control"),
               "treatment": sum(1 for k in key if k["arm"] == "treatment"),
               "anchor": sum(1 for k in key if k["arm"] == "anchor")},
    "anchors": [k for k in key if k["arm"] == "anchor"],
    "key": key,
}, ensure_ascii=False, indent=1), encoding="utf-8")
print("total", len(rows), "counts", Counter(k["arm"] for k in key),
      "anchor scores", [k["known_score"] for k in key if k["arm"] == "anchor"])
