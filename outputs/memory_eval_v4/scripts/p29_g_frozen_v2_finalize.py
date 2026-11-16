# -*- coding: utf-8 -*-
"""冻结集最终分固化 + 记分卡（56 条相关查询主分母，指标口径与开发集一致）。"""
import hashlib
import json
import sys
import io
import statistics
from collections import defaultdict, Counter
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
FROZEN = ROOT / "outputs/memory_eval_v4/frozen"
DEV = ROOT / "outputs/memory_eval_v4/dev"
HANDOFF = DEV / "handoff"
WORK = FROZEN / "work"

# hash 复核（评估后不得改；记录本次评估所用 hash）
sha = hashlib.sha256((FROZEN / "frozen_set_v2.json").read_bytes()).hexdigest()
manifest = json.loads((FROZEN / "frozen_set_v2_manifest.json").read_text(encoding="utf-8"))
assert sha == manifest["sha256"], "冻结集在评估期间被改动！"
print(f"[hash] 评估后复核通过: {sha}")

frozen = json.loads((FROZEN / "frozen_set_v2.json").read_text(encoding="utf-8"))
frozenq = {q["id"]: q for q in frozen["queries"]}
returns = json.loads((WORK / "frozen_v2_s3_returns.json").read_text(encoding="utf-8"))["returns"]
key = {k["entry_id"]: k for k in json.loads((WORK / "frozen_v2_scoring_key.json").read_text(encoding="utf-8"))}
rater1 = {r["entry_id"]: r for r in json.loads((HANDOFF / "utility_scores_frozen_v2_rater1.json").read_text(encoding="utf-8"))}
adjmap = {m["case_id"]: m["entry_id"] for m in json.loads((WORK / "frozen_v2_adjudication_key.json").read_text(encoding="utf-8"))["mapping"]}
adj = {adjmap[r["case_id"]]: r for r in json.loads((HANDOFF / "adjudication_result_frozen_v2.json").read_text(encoding="utf-8"))}

finals = {}
for eid, r1 in rater1.items():
    if eid in adj:
        finals[eid] = {"final_score": adj[eid]["final_score"], "score_source": "adjudicator"}
        assert adj[eid]["final_reference_ok"] == "yes", eid
    else:
        finals[eid] = {"final_score": r1["score"], "score_source": "rater1"}

rows = []
for eid, k in key.items():
    rows.append({**k, **finals[eid], "actionability": rater1[eid].get("actionability"),
                 "confidence": rater1[eid].get("confidence")})
(WORK / "frozen_v2_final_scores.json").write_text(json.dumps({
    "note": f"冻结集 v2 S3 返回条目最终分：{len(rows)} 条。第一位评估员评全量，16 条复核（3 条分歧由第三人裁定）。",
    "score_dist": dict(Counter(r["final_score"] for r in rows)),
    "rows": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"{len(rows)}条最终分分布:", dict(Counter(r["final_score"] for r in rows)),
      "来源:", dict(Counter(r["score_source"] for r in rows)))

# 记分卡
qid_scores = defaultdict(list)
for r in rows:
    qid_scores[r["qid"]].append(r["final_score"])

relevant = [q for q in frozen["queries"] if q["label"] in ("direct", "partial")]
irrelevant = [q for q in frozen["queries"] if q["label"] == "irrelevant"]


def cov(th):
    hit = 0
    for q in relevant:
        ss = qid_scores.get(q["id"], [])
        # 空返回（S3 未返回任何条目）按未覆盖计
        if ss and max(ss) >= th:
            hit += 1
    return hit, len(relevant)


empty_relevant = [q["id"] for q in relevant if not qid_scores.get(q["id"])]
irr_recall = [q["id"] for q in irrelevant if returns.get(q["id"])]

all_scores = [r["final_score"] for r in rows]
# 直接查询旧证据命中：返回集合包含至少一条证据记忆
direct_hits = 0
for q in frozen["queries"]:
    if q["label"] != "direct":
        continue
    ev = set(q.get("evidence") or [])
    got = {c["memory_id"] for c in returns.get(q["id"], [])}
    if got & ev:
        direct_hits += 1
n_direct = sum(1 for q in frozen["queries"] if q["label"] == "direct")

card = {
    "note": "冻结集 v2 记分卡：56 条相关查询主分母（40 直接 + 16 部分），指标口径与开发集一致。",
    "frozen_sha256": sha,
    "coverage_ge_0.5": dict(zip(("hit", "denominator", "rate"), (*cov(0.5)[:2], round(cov(0.5)[0] / 56, 4)))),
    "coverage_ge_0.75": dict(zip(("hit", "denominator", "rate"), (*cov(0.75)[:2], round(cov(0.75)[0] / 56, 4)))),
    "coverage_eq_1.0": dict(zip(("hit", "denominator", "rate"), (*cov(1.0)[:2], round(cov(1.0)[0] / 56, 4)))),
    "empty_relevant": {"count": len(empty_relevant), "qids": empty_relevant,
                       "rate": round(len(empty_relevant) / 56, 4)},
    "irrelevant_recall": {"hit": len(irr_recall), "denominator": 24,
                          "rate": round(len(irr_recall) / 24, 4), "qids": irr_recall},
    "entry_all": {
        "entries": len(all_scores),
        "available_rate_ge_0.5": round(sum(1 for s in all_scores if s >= 0.5) / len(all_scores), 4),
        "irrelevant_rate_eq_0": round(sum(1 for s in all_scores if s == 0) / len(all_scores), 4),
        "weighted_mean": round(statistics.mean(all_scores), 4),
    },
    "direct_evidence_hit": {"hit": direct_hits, "denominator": n_direct,
                            "rate": round(direct_hits / n_direct, 4)},
}
(WORK / "frozen_v2_scorecard.json").write_text(json.dumps(card, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(card, ensure_ascii=False, indent=1))

# 判定层单独（P0 对照）
judge = json.loads((WORK / "frozen_v2_judge_result.json").read_text(encoding="utf-8"))
judge_relevant_return = [r for r in judge["rows"] if r["label"] != "irrelevant" and not r["empty"]]
print()
print(f"对照：判定层单独（P0）相关查询有返回 {len(judge_relevant_return)}/56；S3 后空返回 {len(empty_relevant)}/56")
