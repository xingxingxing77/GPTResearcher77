# -*- coding: utf-8 -*-
"""独立盲出题：记分卡（只汇总评估员分数，不自行评分）。

输入：
- 答案对照键：dev/handoff/独立盲出题-答案对照键.json
- rater1：dev/handoff/独立盲出题-评分结果-rater1.json（评估员产出）
- rater2：dev/handoff/独立盲出题-评分结果-rater2.json（可选）
- 裁定：dev/handoff/独立盲出题-裁定结果.json（可选，{entry_id, final_score}）
输出：frozen/work/blind_set_scorecard.json
"""
import io
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
ROOT = Path(r"E:\GPT Researcher")
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
HANDOFF = ROOT / "outputs/评测资产/长期情景记忆/v4/dev/handoff"


def wilson(k, n, z=1.96):
    if n == 0:
        return None, None
    p = k / n
    denom = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt((p * (1 - p) / n + z * z / (4 * n * n)))
    return max(0.0, (centre - margin) / denom), min(1.0, (centre + margin) / denom)


key_rows = json.loads((HANDOFF / "独立盲出题-答案对照键.json").read_text(encoding="utf-8"))["key"]
key = {r["entry_id"]: r for r in key_rows}

r1_path = HANDOFF / "独立盲出题-评分结果-rater1.json"
if not r1_path.exists():
    raise SystemExit("缺少 rater1 评分结果：" + str(r1_path))
r1 = {r["entry_id"]: r for r in json.loads(r1_path.read_text(encoding="utf-8"))}

r2_scores = {}
r2_path = HANDOFF / "独立盲出题-评分结果-rater2.json"
if r2_path.exists():
    r2key = {m["review_id"]: m["entry_id"] for m in json.loads(
        (HANDOFF / "独立盲出题-评分包-rater2对照键.json").read_text(encoding="utf-8"))["mapping"]}
    for r in json.loads(r2_path.read_text(encoding="utf-8")):
        r2_scores[r2key[r["review_id"]]] = r["score"]

adj = {}
adj_path = HANDOFF / "独立盲出题-裁定结果.json"
if adj_path.exists():
    for r in json.loads(adj_path.read_text(encoding="utf-8")):
        adj[r["entry_id"]] = r.get("final_score")

rows = []
for eid, k in key.items():
    if eid not in r1:
        continue
    final = adj.get(eid, r1[eid]["score"])
    rows.append({**k, "score_rater1": r1[eid]["score"], "score_rater2": r2_scores.get(eid),
                 "final_score": final, "reference_ok": r1[eid].get("reference_ok", "yes")})
rows.sort(key=lambda r: r["entry_id"])

blocks = defaultdict(list)
for r in rows:
    blocks[r["block"]].append(r)

summary = {}
for block, items in blocks.items():
    scores = [r["final_score"] for r in items]
    hit = sum(1 for s in scores if s >= 0.75)
    lo, hi = wilson(hit, len(scores))
    summary[block] = {
        "n": len(scores), "mean": round(statistics.mean(scores), 4) if scores else None,
        "ge_0.75": hit, "ge_0.75_rate": round(hit / len(scores), 4) if scores else None,
        "ge_0.75_ci95": [None if lo is None else round(lo, 4), None if hi is None else round(hi, 4)],
    }

all_scores = [r["final_score"] for r in rows]
hit = sum(1 for s in all_scores if s >= 0.75)
lo, hi = wilson(hit, len(all_scores))
overall = {"n": len(all_scores), "mean": round(statistics.mean(all_scores), 4) if all_scores else None,
           "ge_0.75": hit, "ge_0.75_rate": round(hit / len(all_scores), 4) if all_scores else None,
           "ge_0.75_ci95": [None if lo is None else round(lo, 4), None if hi is None else round(hi, 4)]}

audit_path = HANDOFF / "独立盲出题-空返回与无覆盖审计.json"
audit = json.loads(audit_path.read_text(encoding="utf-8")) if audit_path.exists() else {}
answers = {a["id"]: a for a in json.loads(
    (WORK / "blind_product_answers.json").read_text(encoding="utf-8"))["items"]}
lat = [a["latency_ms"] for a in answers.values() if a.get("latency_ms") is not None]
lat.sort()


def pct(ps, q):
    if not ps:
        return None
    idx = min(len(ps) - 1, max(0, int(round(q * (len(ps) - 1)))))
    return ps[idx]


evidence_hit = 0
evidence_total = 0
double_complete = 0
double_total = 0
for r in rows:
    ev = set(r.get("evidence_ids") or [])
    delivered = set(r.get("delivered") or [])
    if ev:
        evidence_total += 1
        if ev & delivered:
            evidence_hit += 1
        if r["coverage"] == "direct_multi":
            double_total += 1
            if ev <= delivered:
                double_complete += 1

result = {
    "note": "独立盲出题 30 条（用户认定为真人题）。只汇总评估员分数；空返回/无覆盖为护栏，不并入答案分。",
    "set_sha256": "671be4c227fdf73183485fba46d498935938b2c4c4375bba8e7eac9205b9ddfe",
    "scored_entries": len(rows),
    "overall": overall,
    "by_block": summary,
    "guardrails": {
        "empty_return": len(audit.get("empty_returns", [])),
        "empty_return_examples": [e["id"] for e in audit.get("empty_returns", [])],
        "none_coverage_total": len(audit.get("none_coverage", [])),
        "none_coverage_delivered": sum(1 for e in audit.get("none_coverage", []) if e.get("nonempty_delivery")),
        "none_coverage_delivered_ids": [e["id"] for e in audit.get("none_coverage", []) if e.get("nonempty_delivery")],
        "evidence_hit": evidence_hit, "evidence_total": evidence_total,
        "double_evidence_complete": double_complete, "double_evidence_total": double_total,
    },
    "latency_ms": {"n": len(lat), "p50": pct(lat, 0.5), "p95": pct(lat, 0.95), "max": lat[-1] if lat else None},
    "rater2_checked": len(r2_scores),
    "rows": rows,
}
(WORK / "blind_set_scorecard.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")

print(json.dumps({k: result[k] for k in ("scored_entries", "overall", "by_block", "guardrails", "latency_ms")},
                 ensure_ascii=False, indent=1))
