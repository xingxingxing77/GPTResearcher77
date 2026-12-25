# -*- coding: utf-8 -*-
"""冻结集 v2 写侧 A/B：联合盲评包（基线 + 跨记忆处理 + 8 条隐藏锚点）。

- 同一条 (qid, memory_id, 文本) 去重；同一文本同时服务两臂时只评一次。
- 8 条锚点从基线条目按历史分数分层抽（1.0/0.75/0.5/0.25 各 2），隐藏。
输出：handoff/utility_scoring_frozen_v2_joint_input.json + frozen_v2_joint_key.json
"""
import hashlib
import json
import sys
import io
from collections import defaultdict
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
original = {m["memory_id"]: m["summary"] for m in json.loads((DEV / "memory_full_text.json").read_text(encoding="utf-8"))}
cm = {m["memory_id"]: m["summary"] for m in json.loads((WORK / "write_side_crossmem_summary.json").read_text(encoding="utf-8"))}
base_returns = json.loads((WORK / "frozen_v2_s3_returns.json").read_text(encoding="utf-8"))["returns"]
cm_returns = json.loads((WORK / "frozen_v2_cm_s3_returns.json").read_text(encoding="utf-8"))["returns"]
base_final = json.loads((WORK / "frozen_v2_final_scores.json").read_text(encoding="utf-8"))["rows"]
base_scores = {(r["qid"], r["memory_id"]): float(r["final_score"]) for r in base_final}
rubric = json.loads((HANDOFF / "utility_scoring_frozen_v2_input.json").read_text(encoding="utf-8"))["rubric"]

entries = {}
def add(qid, mid, text, arm):
    h = SHA(text)[:12]
    key = (qid, mid, h)
    if key not in entries:
        q = qmap[qid]
        ev = list(dict.fromkeys(q.get("evidence") or []))
        ref = "\n\n".join(original[m] for m in ev) if ev else "（该查询没有标注证据）"
        entries[key] = {"qid": qid, "memory_id": mid, "text_hash": h,
                        "query": q["q"], "memory_text": text, "reference_answer": ref,
                        "arms": set(), "historical": None}
    entries[key]["arms"].add(arm)
    return key

for qid, items in base_returns.items():
    if qid not in qmap or qmap[qid]["label"] == "irrelevant":
        continue
    for it in items:
        k = add(qid, it["memory_id"], original[it["memory_id"]], "baseline")
        entries[k]["historical"] = base_scores.get((qid, it["memory_id"]))

for qid, items in cm_returns.items():
    if qid not in qmap or qmap[qid]["label"] == "irrelevant":
        continue
    for it in items:
        add(qid, it["memory_id"], cm[it["memory_id"]], "treatment")

# 8 条锚点：基线条目，按历史分数分层各 2
pool = [(k, e["historical"]) for k, e in entries.items() if "baseline" in e["arms"] and e["historical"] is not None]
by_score = defaultdict(list)
for k, s in pool:
    by_score[float(s)].append(k)
anchor_keys = []
for s in (1.0, 0.75, 0.5, 0.25):
    cand = sorted(by_score.get(s, []), key=lambda k: SHA("anchor|" + "|".join(k)))
    anchor_keys.extend(cand[:2])

keys = sorted(entries, key=lambda k: SHA("joint|" + "|".join(k)))
rows, keyrows = [], []
for i, k in enumerate(keys, 1):
    e = entries[k]
    eid = f"J{i:03d}"
    rows.append({"entry_id": eid, "query": e["query"], "memory_text": e["memory_text"],
                 "reference_answer": e["reference_answer"]})
    keyrows.append({"entry_id": eid, "qid": e["qid"], "memory_id": e["memory_id"],
                    "text_hash": e["text_hash"], "arms": sorted(e["arms"]),
                    "anchor": k in anchor_keys, "historical": e["historical"]})

(HANDOFF / "utility_scoring_frozen_v2_joint_input.json").write_text(json.dumps({
    "note": "冻结集 v2 写侧联合盲评包：基线条目 + 跨记忆处理条目去重，含 8 条隐藏锚点；已打乱匿名。",
    "rubric": rubric,
    "entries": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
(WORK / "frozen_v2_joint_key.json").write_text(json.dumps({
    "mapping": keyrows, "anchors": len(anchor_keys),
}, ensure_ascii=False, indent=1), encoding="utf-8")
from collections import Counter
print("entries:", len(rows), "arms:", dict(Counter(tuple(r["arms"]) for r in keyrows)),
      "anchors:", len(anchor_keys), "anchor scores:", [entries[k]["historical"] for k in anchor_keys])
