# -*- coding: utf-8 -*-
"""联合盲评记分卡：控制 vs 处理（同一评分员）、锚点校准、位置偏差、配对差值。

输出：frozen/work/v8_joint2_scorecard.json
"""
import io
import json
import random
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
W = ROOT / "outputs/memory_eval_v4/frozen/work"
H = ROOT / "outputs/memory_eval_v4/dev/handoff"

key = json.loads((W / "v8_joint2_key.json").read_text(encoding="utf-8"))
kmap = {k["entry_id"]: k for k in key["key"]}
r1 = {}
for p in (1, 2, 3, 4):
    for r in json.loads((H / f"v8_joint2_scores_rater1_part{p}.json").read_text(encoding="utf-8")):
        r1[r["entry_id"]] = r
r2key = json.loads((W / "v8_joint2_rater2_key.json").read_text(encoding="utf-8"))
r2map = {m["review_id"]: m["entry_id"] for m in r2key["mapping"]}
r2 = {r2map[r["review_id"]]: r for r in json.loads((H / "v8_joint2_scores_rater2.json").read_text(encoding="utf-8"))}
adjkey = json.loads((W / "v8_joint2_adjudication_key.json").read_text(encoding="utf-8"))
adjmap = {m["case_id"]: m["entry_id"] for m in adjkey["mapping"]}
adj = {adjmap[r["case_id"]]: r for r in json.loads((H / "v8_joint2_adjudication_result.json").read_text(encoding="utf-8"))}

final = {}
for eid, r in r1.items():
    if eid in adj:
        final[eid] = {"score": adj[eid]["final_score"], "source": "adjudicator",
                      "reference_ok": adj[eid].get("final_reference_ok", "yes")}
    else:
        final[eid] = {"score": r["score"], "source": "rater1", "reference_ok": r.get("reference_ok", "yes")}

group = json.loads((W / "frozen_w8_partial_grouping.json").read_text(encoding="utf-8"))
answerable = set(group["answerable"])
v = {q["id"]: q for q in json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]}
qids_by_block = {
    "单记忆直接": [q for q in v if v[q]["label"] == "direct_single"],
    "双记忆直接": [q for q in v if v[q]["label"] == "direct_double"],
    "部分-可回答": sorted(answerable),
    "部分-数据缺口": [q for q in v if v[q]["label"] == "partial" and q not in answerable],
}


def block_stats(scores, qids):
    vals = [scores[q] for q in qids if q in scores]
    missing = [q for q in qids if q not in scores]
    n = len(vals)
    if not n:
        return {"n": 0, "missing": missing}
    return {"n": n, "missing": missing, "mean": round(statistics.mean(vals), 4),
            "ge_0.5": sum(1 for s in vals if s >= 0.5),
            "ge_0.75": sum(1 for s in vals if s >= 0.75),
            "eq_1.0": sum(1 for s in vals if s >= 1.0)}


arm_scores = {"control": {}, "treatment": {}, "anchor": {}}
for eid, k in kmap.items():
    arm_scores[k["arm"]][k["qid"]] = final[eid]["score"]

blocks = {arm: {name: block_stats(arm_scores[arm], qids) for name, qids in qids_by_block.items()}
          for arm in ("control", "treatment")}

# 锚点校准
anchors = []
for eid, k in kmap.items():
    if k["arm"] != "anchor":
        continue
    known = float(k["known_score"])
    got = float(final[eid]["score"])
    anchors.append({"entry_id": eid, "qid": k["qid"], "label": k["label"],
                    "known": known, "joint": got, "drift": round(got - known, 2)})
drifts = [abs(a["drift"]) for a in anchors]
calib = {"mean_abs_drift": round(statistics.mean(drifts), 4),
         "max_abs_drift": round(max(drifts), 4),
         "count_ge_0.25": sum(1 for d in drifts if d >= 0.25),
         "anchors": anchors}

# 位置偏差（按包内位置前后半）
pos = {k["entry_id"]: k["position"] for k in key["key"]}
half = len(key["key"]) / 2
position = {}
for arm in ("control", "treatment", "anchor"):
    eids = [eid for eid, k in kmap.items() if k["arm"] == arm]
    first = [final[e]["score"] for e in eids if pos[e] <= half]
    second = [final[e]["score"] for e in eids if pos[e] > half]
    position[arm] = {"first_half_mean": round(statistics.mean(first), 4) if first else None,
                     "second_half_mean": round(statistics.mean(second), 4) if second else None,
                     "diff": round(statistics.mean(first) - statistics.mean(second), 4) if first and second else None}

# 配对差值（同一 qid 的处理 - 控制）
paired = []
for qid in sorted(set(arm_scores["control"]) & set(arm_scores["treatment"])):
    paired.append((qid, arm_scores["treatment"][qid] - arm_scores["control"][qid]))
deltas = [d for _q, d in paired]
rng = random.Random(20261116)
boot = []
for _ in range(10000):
    sample = [deltas[rng.randrange(len(deltas))] for _ in range(len(deltas))]
    boot.append(statistics.mean(sample))
boot.sort()
pair = {"n": len(deltas), "mean_delta": round(statistics.mean(deltas), 4),
        "ci95": [round(boot[250], 4), round(boot[9750], 4)],
        "up": sum(1 for d in deltas if d > 0), "down": sum(1 for d in deltas if d < 0),
        "same": sum(1 for d in deltas if d == 0),
        "changed": [{"qid": q, "delta": d, "arm": "treatment-control"} for q, d in paired if d != 0]}

out = {
    "note": "v8 联合盲评 A/B：控制+处理同包、打乱匿名、8 条 W1 锚点；rater1 全量、rater2 25%、分歧裁定。",
    "counts": key["counts"],
    "blocks": blocks,
    "calibration": calib,
    "position_bias": position,
    "paired": pair,
    "score_dist": dict(Counter(str(final[e]["score"]) for e in kmap)),
}
(W / "v8_joint2_scorecard.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
for arm in ("control", "treatment"):
    print(arm, json.dumps(blocks[arm], ensure_ascii=False))
print("calibration", json.dumps({k: v for k, v in calib.items() if k != "anchors"}, ensure_ascii=False))
for a in calib["anchors"]:
    print(" anchor", a)
print("position", json.dumps(position, ensure_ascii=False))
print("paired", json.dumps(pair, ensure_ascii=False))
