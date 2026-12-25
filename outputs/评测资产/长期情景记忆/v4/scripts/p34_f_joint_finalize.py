# -*- coding: utf-8 -*-
"""冻结集 v2 写侧联合 A/B：固化最终分 + 两臂记分卡 + 8 锚点校准门 + 效果门。

输入：joint 盲评包 key、rater1/rater2/裁定、基线与跨记忆返回。
输出：frozen_v2_joint_ab.json。
"""
import hashlib
import json
import math
import statistics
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
relevant = [q for q in frozen["queries"] if q["label"] in ("direct", "partial")]
original = {m["memory_id"]: m["summary"] for m in json.loads((DEV / "memory_full_text.json").read_text(encoding="utf-8"))}
cm = {m["memory_id"]: m["summary"] for m in json.loads((WORK / "write_side_crossmem_summary.json").read_text(encoding="utf-8"))}
key = json.loads((WORK / "frozen_v2_joint_key.json").read_text(encoding="utf-8"))["mapping"]
r1 = {r["entry_id"]: r for r in json.loads((HANDOFF / "utility_scores_frozen_v2_joint_rater1.json").read_text(encoding="utf-8"))}
r2 = {}
r2key_path = WORK / "frozen_v2_joint_rater2_key.json"
if r2key_path.exists():
    r2map = {m["review_id"]: m["entry_id"] for m in json.loads(r2key_path.read_text(encoding="utf-8"))["mapping"]}
    r2path = HANDOFF / "utility_scores_frozen_v2_joint_rater2.json"
    if r2path.exists():
        r2 = {r2map[x["review_id"]]: x for x in json.loads(r2path.read_text(encoding="utf-8"))}
adj = {}
adjpath = HANDOFF / "adjudication_result_frozen_v2_joint.json"
if adjpath.exists():
    adjmap = {m["case_id"]: m["entry_id"] for m in json.loads((WORK / "frozen_v2_joint_adjudication_key.json").read_text(encoding="utf-8"))["mapping"]}
    adj = {adjmap[x["case_id"]]: x for x in json.loads(adjpath.read_text(encoding="utf-8"))}

finals, sources = {}, {}
for eid in r1:
    if eid in adj:
        finals[eid] = float(adj[eid]["final_score"]); sources[eid] = "adjudicator"
    elif eid in r2:
        finals[eid] = float(r1[eid]["score"]); sources[eid] = "both_agree"
    else:
        finals[eid] = float(r1[eid]["score"]); sources[eid] = "rater1"

# entry_id by (qid,mid,hash)
lookup = {}
for m in key:
    lookup[(m["qid"], m["memory_id"], m["text_hash"])] = m["entry_id"]

base_returns = json.loads((WORK / "frozen_v2_s3_returns.json").read_text(encoding="utf-8"))["returns"]
cm_returns = json.loads((WORK / "frozen_v2_cm_s3_returns.json").read_text(encoding="utf-8"))["returns"]


def arm_byq(returns, summary):
    by = defaultdict(list)
    missing = []
    for qid, items in returns.items():
        if qid not in qmap or qmap[qid]["label"] == "irrelevant":
            continue
        for it in items:
            mid = it["memory_id"]
            h = SHA(summary[mid])[:12]
            eid = lookup.get((qid, mid, h))
            if eid is None:
                missing.append((qid, mid))
                continue
            by[qid].append(finals[eid])
    return by, missing


base_by, base_missing = arm_byq(base_returns, original)
cm_by, cm_missing = arm_byq(cm_returns, cm)


def card(by):
    out = {}
    for label in ("direct", "partial"):
        qs = [q for q in relevant if q["label"] == label]
        for th in (0.5, 0.75, 1.0):
            hit = sum(1 for q in qs if by.get(q["id"]) and max(by[q["id"]]) >= th)
            out[f"{label}_ge_{th}"] = {"hit": hit, "denominator": len(qs), "rate": round(hit / len(qs), 4)}
    for th in (0.5, 0.75, 1.0):
        hit = sum(1 for q in relevant if by.get(q["id"]) and max(by[q["id"]]) >= th)
        out[f"all_ge_{th}"] = {"hit": hit, "denominator": len(relevant), "rate": round(hit / len(relevant), 4)}
    scores = [s for ss in by.values() for s in ss]
    out["entries"] = len(scores)
    out["entry_available_ge_0.5"] = round(sum(1 for s in scores if s >= 0.5) / len(scores), 4) if scores else None
    out["entry_mean"] = round(statistics.mean(scores), 4) if scores else None
    out["empty"] = sum(1 for q in relevant if not by.get(q["id"]))
    return out


base_card, cm_card = card(base_by), card(cm_by)

# 锚点校准
anchor_rows = []
for m in key:
    if not m.get("anchor"):
        continue
    eid = m["entry_id"]
    h = m["historical"]
    n = finals[eid]
    anchor_rows.append({"entry_id": eid, "qid": m["qid"], "memory_id": m["memory_id"],
                        "baseline": h, "joint": n,
                        "delta": None if h is None else round(n - h, 2)})
deltas = [abs(x["delta"]) for x in anchor_rows if x["delta"] is not None]
bad = [x for x in anchor_rows if x["delta"] is not None and abs(x["delta"]) >= 0.25]
max_pos = max([x["delta"] for x in anchor_rows if x["delta"] is not None] or [0])
calib = {
    "anchors": len(anchor_rows), "deltas": [x["delta"] for x in anchor_rows],
    "mean_abs_delta": round(statistics.mean(deltas), 3) if deltas else None,
    "bad_ge_0.25": len(bad), "max_positive_delta": max_pos,
    "pass": len(anchor_rows) >= 8 and len(bad) == 0 and (statistics.mean(deltas) <= 0.1 if deltas else False),
}

# 效果门
def gain(th):
    b = base_card[f"all_ge_{th}"]["hit"]
    t = cm_card[f"all_ge_{th}"]["hit"]
    return t - b, b, t

g05, b05, t05 = gain(0.5)
g075, b075, t075 = gain(0.75)
# 悲观锚点校正：处理分统一减 max_pos
pess_by = {q: [max(0.0, s - max_pos) for s in ss] for q, ss in cm_by.items()}
pess_card = card(pess_by)
pg05 = pess_card["all_ge_0.5"]["hit"] - b05
pg075 = pess_card["all_ge_0.75"]["hit"] - b075
trade = {
    "entry_available_drop": round((cm_card["entry_available_ge_0.5"] or 0) - (base_card["entry_available_ge_0.5"] or 0), 4),
    "empty_increase": cm_card["empty"] - base_card["empty"],
}
trade["pass"] = trade["entry_available_drop"] >= -0.01 and trade["empty_increase"] <= 0

# McNemar（配对查询是否 ≥0.5）
bq = {q: (max(base_by[q]) if base_by.get(q) else None) for q in base_by}
tq = {q: (max(cm_by[q]) if cm_by.get(q) else None) for q in cm_by}
qs = [q["id"] for q in relevant]
disc_b = [q for q in qs if (bq.get(q) or -1) >= 0.5 and (tq.get(q) or -1) < 0.5]
disc_c = [q for q in qs if (bq.get(q) or -1) < 0.5 and (tq.get(q) or -1) >= 0.5]
n = len(disc_b) + len(disc_c)
if n == 0:
    p = 1.0
else:
    k = min(len(disc_b), len(disc_c))
    p = min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) * (0.5 ** n))
mcnemar = {"baseline_only": len(disc_b), "treatment_only": len(disc_c), "p": round(p, 4)}

effect = {
    "gain_ge_0.5": g05, "baseline_ge_0.5": b05, "treatment_ge_0.5": t05,
    "gain_ge_0.75": g075, "baseline_ge_0.75": b075, "treatment_ge_0.75": t075,
    "pessimistic_gain_ge_0.5": pg05, "pessimistic_gain_ge_0.75": pg075,
    "pass": (g05 >= 3 or g075 >= 2) and (pg05 >= 3 or pg075 >= 2) and trade["pass"] and p < 0.1,
}
verdict = "supported" if (calib["pass"] and effect["pass"]) else "not_demonstrated"

(WORK / "frozen_v2_joint_ab.json").write_text(json.dumps({
    "note": "冻结集 v2 写侧联合 A/B：基线 vs 跨记忆显著性事实集合；8 锚点校准 + 效果门。",
    "arms": {"baseline": base_card, "treatment": cm_card},
    "anchors": {"rows": anchor_rows, **calib},
    "effect": effect, "trade": trade, "mcnemar": mcnemar,
    "missing_entries": {"baseline": base_missing[:10], "treatment": cm_missing[:10]},
    "score_sources": {k: sum(1 for v in sources.values() if v == k) for k in set(sources.values())},
    "verdict": verdict,
}, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps({"baseline": base_card, "treatment": cm_card, "anchors": calib,
                  "effect": effect, "trade": trade, "mcnemar": mcnemar, "verdict": verdict},
                 ensure_ascii=False, indent=1))
