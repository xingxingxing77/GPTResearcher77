# -*- coding: utf-8 -*-
"""Simulate partial-return policies on the 138-query scorecard after the 225 ratings land.

Requires:
  dev/p18_r_empty225_key.json
  dev/p18_r_empty225_final_scores.json
  dev/p18_p_full200_final_scores.json   (existing 116 entries / 93 hits)
  dev/dev_set_v2.json

Policies:
  P0 current (no partial return)
  P1 top1 / P2 top3 / P3 top5 for all 45 empty queries
  P4 top1 with rerank-score guardrail X
  P5 top3 with rerank-score guardrail X
  P6 partial-only fallback (top1/top3) with guardrail X
X grid: 3.5..10.0 step 0.5.
"""
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/memory_eval_v4/dev"
LOAD = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))
DUMP = lambda p, o: Path(p).write_text(json.dumps(o, ensure_ascii=False, indent=1), encoding="utf-8")

KEY = LOAD(DEV / "p18_r_empty225_key.json")
FINAL = {r["entry_id"]: r for r in LOAD(DEV / "p18_r_empty225_final_scores.json")["rows"]}
BASE = LOAD(DEV / "p18_p_full200_final_scores.json")["rows"]
dev = LOAD(DEV / "dev_set_v2.json")
devq = {q["id"]: q for q in dev["queries"]}
disputed = {q["id"] for q in dev["queries"] if q.get("label_status") == "disputed"}
relevant = [q["id"] for q in dev["queries"] if q["label"] in ("direct", "partial") and q["id"] not in disputed]
direct = [q["id"] for q in dev["queries"] if q["label"] == "direct" and q["id"] not in disputed]

empty_qids = sorted({k["qid"] for k in KEY})
assert len(empty_qids) == 45, len(empty_qids)
existing_by_q = defaultdict(list)
for r in BASE:
    existing_by_q[r["qid"]].append(r["final_score"])
hits93 = {q for q in relevant if q in existing_by_q}
assert len(hits93) == 93, len(hits93)

# candidate rows per empty query, ordered by rerank_rank
cand = defaultdict(list)
for k in KEY:
    eid = k["entry_id"]
    cand[k["qid"]].append({
        "entry_id": eid, "rank": k["rerank_rank"], "rerank_score": k["rerank_score"],
        "is_evidence": k["is_evidence"], "score": FINAL[eid]["final_score"],
        "reference_ok": FINAL[eid]["final_reference_ok"],
    })
for q in cand:
    cand[q].sort(key=lambda x: x["rank"])

X_GRID = [round(3.5 + 0.5 * i, 1) for i in range(14)]  # 3.5..10.0


def make_policy(k, x=None, only_partial=False):
    """Return {qid: [candidate rows]} for the policy."""
    out = {}
    for qid in empty_qids:
        if only_partial and devq[qid]["label"] != "partial":
            continue
        rows = cand[qid]
        if x is not None and rows[0]["rerank_score"] < x:
            continue
        out[qid] = rows[:k]
    return out


def make_oracle_best():
    """Upper bound: return the single best candidate per query by final utility (not deployable)."""
    return {qid: [max(cand[qid], key=lambda r: (r["score"], -r["rank"]))] for qid in empty_qids}


def evaluate(name, returned):
    # coverage on 138
    qmax = {}
    for q in relevant:
        vals = list(existing_by_q.get(q, []))
        if q in returned:
            vals += [r["score"] for r in returned[q]]
        qmax[q] = max(vals) if vals else None

    def cov(th):
        hit = sum(1 for q in relevant if qmax[q] is not None and qmax[q] >= th)
        return {"hit": hit, "denominator": len(relevant), "rate": round(hit / len(relevant), 4)}

    empty = sum(1 for q in relevant if qmax[q] is None)
    new_rows = [r for rows in returned.values() for r in rows]
    new_scores = [r["score"] for r in new_rows]
    all_scores = [r["final_score"] for r in BASE] + new_scores
    new_stats = {
        "returned_entries": len(new_scores),
        "useful_ge_0.5": sum(1 for s in new_scores if s >= 0.5),
        "useless_lt_0.5": sum(1 for s in new_scores if s < 0.5),
        "irrelevant_eq_0": sum(1 for s in new_scores if s == 0),
        "precision_ge_0.5": round(sum(1 for s in new_scores if s >= 0.5) / len(new_scores), 4) if new_scores else None,
        "useless_rate": round(sum(1 for s in new_scores if s < 0.5) / len(new_scores), 4) if new_scores else None,
    }
    all_stats = {
        "entries": len(all_scores),
        "available_rate_ge_0.5": round(sum(1 for s in all_scores if s >= 0.5) / len(all_scores), 4),
        "complete_rate_eq_1.0": round(sum(1 for s in all_scores if s == 1.0) / len(all_scores), 4),
        "irrelevant_rate_eq_0": round(sum(1 for s in all_scores if s == 0) / len(all_scores), 4),
        "weighted_mean": round(statistics.mean(all_scores), 4),
    }
    direct_cov = {
        "hit": sum(1 for q in direct if qmax[q] is not None and qmax[q] >= 0.5),
        "denominator": len(direct),
        "rate": round(sum(1 for q in direct if qmax[q] is not None and qmax[q] >= 0.5) / len(direct), 4),
    }
    target = {
        "coverage_ge_0.5": cov(0.5)["rate"] >= 0.95,
        "coverage_ge_0.75": cov(0.75)["rate"] >= 0.90,
        "entry_available": all_stats["available_rate_ge_0.5"] >= 0.90,
        "irrelevant_le_5pct": all_stats["irrelevant_rate_eq_0"] <= 0.05,
        "empty_le_10pct": empty / len(relevant) <= 0.10,
    }
    return {
        "policy": name,
        "returned_queries": len(returned),
        "coverage_138": {"ge_0.5": cov(0.5), "ge_0.75": cov(0.75), "eq_1.0": cov(1.0)},
        "empty_138": {"count": empty, "rate": round(empty / len(relevant), 4)},
        "direct_coverage_99": direct_cov,
        "new_returns": new_stats,
        "entry_all": all_stats,
        "target_check": target,
    }


results = []
results.append(evaluate("P0_current", {}))
results.append(evaluate("P1_top1", make_policy(1)))
results.append(evaluate("P2_top3", make_policy(3)))
results.append(evaluate("P3_top5", make_policy(5)))
results.append(evaluate("P7_oracle_best_top5", make_oracle_best()))
for x in X_GRID:
    results.append(evaluate(f"P4_top1_ge{x}", make_policy(1, x)))
for x in X_GRID:
    results.append(evaluate(f"P5_top3_ge{x}", make_policy(3, x)))
for k in (1, 3):
    for x in X_GRID:
        results.append(evaluate(f"P6_partial_top{k}_ge{x}", make_policy(k, x, only_partial=True)))

out = {
    "note": "Policy simulation on the confirmed 138 denominator. Existing 93 hits keep report 20 final scores; "
            "the 45 empty queries use the new 225 ratings. 'irrelevant' = score 0; 'useless' = score < 0.5. "
            "Policies use rerank score as the deployable guardrail; utility scores are only for evaluation.",
    "denominator": 138,
    "existing_hits": 93,
    "empty_queries": 45,
    "x_grid": X_GRID,
    "results": results,
}
DUMP(DEV / "p18_s_partial_return_simulation.json", out)

print(f"{'policy':24} {'ret_q':>5} {'cov@.5':>8} {'cov@.75':>8} {'empty':>7} {'new':>5} {'useful':>7} {'useless':>8} {'prec':>7} {'entryAvail':>10} {'entryIrr':>9}")
for r in results:
    n = r["new_returns"]
    print(f"{r['policy']:24} {r['returned_queries']:5d} "
          f"{r['coverage_138']['ge_0.5']['rate']:8.4f} {r['coverage_138']['ge_0.75']['rate']:8.4f} "
          f"{r['empty_138']['rate']:7.4f} {n['returned_entries']:5d} {n['useful_ge_0.5']:7d} "
          f"{n['useless_rate'] if n['useless_rate'] is not None else -1:8.4f} "
          f"{n['precision_ge_0.5'] if n['precision_ge_0.5'] is not None else -1:7.4f} "
          f"{r['entry_all']['available_rate_ge_0.5']:10.4f} {r['entry_all']['irrelevant_rate_eq_0']:9.4f}")
print("\n->", DEV / "p18_s_partial_return_simulation.json")
