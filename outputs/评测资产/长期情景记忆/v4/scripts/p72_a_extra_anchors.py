# -*- coding: utf-8 -*-
"""额外 8 条 W1 锚点校准审计（不与 joint2 包内 8 条重复）。"""
import hashlib
import io
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
H = ROOT / "outputs/评测资产/长期情景记忆/v4/dev/handoff"
SHA = lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()

entries = {}
for p in (1, 2):
    for e in json.loads((H / f"w1_answers_scoring_part{p}.json").read_text(encoding="utf-8"))["entries"]:
        entries[e["entry_id"]] = e
key = {k["entry_id"]: k for k in json.loads((W / "frozen_w1_scoring_key.json").read_text(encoding="utf-8"))["key"]}
scores = {r["qid"]: r["final_score"] for r in json.loads((W / "frozen_w1_final_scores.json").read_text(encoding="utf-8"))["rows"]}
used = {k["qid"] for k in json.loads((W / "v8_joint2_key.json").read_text(encoding="utf-8"))["key"] if k["arm"] == "anchor"}
by_score = defaultdict(list)
for eid, k in key.items():
    sc = scores.get(k["qid"])
    if sc is not None and eid in entries and k["qid"] not in used:
        by_score[float(sc)].append(eid)
quotas = {1.0: 2, 0.75: 2, 0.5: 3, 0.25: 1}
picked = []
for sc, q in quotas.items():
    pool = sorted(by_score.get(sc, []), key=lambda x: SHA("calib_extra|" + x))
    picked.extend((sc, eid) for eid in pool[:q])
if len(picked) < 8:
    for sc in sorted(by_score, reverse=True):
        for eid in sorted(by_score[sc], key=lambda x: SHA("calib_extra|" + x)):
            if (sc, eid) not in picked:
                picked.append((sc, eid))
            if len(picked) == 8:
                break
        if len(picked) == 8:
            break
assert len(picked) == 8, len(picked)
rubric = json.loads((W / "v8_joint2_key.json").read_text(encoding="utf-8"))["rubric"]
rows, keyrows = [], []
for i, (sc, eid) in enumerate(picked, 1):
    e = entries[eid]
    cid = f"C{i:02d}"
    rows.append({"entry_id": cid, "query": e["query"], "answer": e["answer"],
                 "reference_answer": e["reference_answer"]})
    keyrows.append({"entry_id": cid, "qid": key[eid]["qid"], "known_score": sc})
(H / "v8_calib_extra.json").write_text(json.dumps({"note": "额外 8 条 W1 锚点校准审计",
                                                    "rubric": rubric, "entries": rows},
                                                   ensure_ascii=False, indent=1), encoding="utf-8")
(W / "v8_calib_extra_key.json").write_text(json.dumps({"key": keyrows}, ensure_ascii=False, indent=1),
                                            encoding="utf-8")
print("anchors", [(k["qid"], k["known_score"]) for k in keyrows])
