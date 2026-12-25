# -*- coding: utf-8 -*-
"""Empty-return funnel diagnosis for the 45 relevant queries that returned nothing.

Reconstructs the production order from offline artifacts:
  rerank top-10 -> threshold 3.5 -> year gate -> batch judge -> top-5.
No model calls. Uses the official evidence labels only for diagnosis, not for grading.
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))
from gpt_researcher.memory.episodic_memory import _extract_years  # noqa: E402

DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
LOAD = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))
DUMP = lambda p, o: Path(p).write_text(json.dumps(o, ensure_ascii=False, indent=1), encoding="utf-8")

dev = LOAD(DEV / "dev_set_v2.json")
devq = {q["id"]: q for q in dev["queries"]}
scores = LOAD(DEV / "rerank_scores_k20_10.json")
summary = {m["memory_id"]: m["summary"] for m in LOAD(DEV / "memory_full_text.json")}
store = set(summary)
cache = LOAD(DEV / "p18_b_judge_cache.json")
key = LOAD(DEV / "p18_n_full200_key.json")
nonempty_qids = {k["qid"] for k in key}


def ordered_candidates(qid):
    sm = scores[qid].get("scores", {})
    return sorted(sm.items(), key=lambda kv: (-kv[1], kv[0]))


def build_pool(qid, threshold):
    passing = [m for m, s in ordered_candidates(qid) if s >= threshold]
    q_years = _extract_years(devq[qid]["q"])
    if q_years:
        kept = []
        for m in passing:
            m_years = _extract_years(devq[qid]["q"] + " " + summary[m])
            if m_years and q_years.isdisjoint(m_years):
                continue
            kept.append(m)
        passing = kept
    return passing[:8]


def judge_of(qid, pool):
    if not pool:
        return "empty_pool", None
    sig = f"{qid}|{'|'.join(pool)}"
    if sig not in cache:
        return "no_cache", None
    val = cache[sig]
    if val is None:
        return "fail_open", None
    return f"approved_{len(val)}", set(val)


empty = [q for q in dev["queries"]
         if q["label"] in ("direct", "partial") and q.get("label_status") != "disputed"
         and q["id"] not in nonempty_qids]

rows = []
for q in empty:
    qid = q["id"]
    ev = list(dict.fromkeys(q.get("evidence") or []))
    cand = ordered_candidates(qid)
    rank = {m: i + 1 for i, (m, _) in enumerate(cand)}
    score = dict(cand)
    ev_in_cand = [m for m in ev if m in score]
    best_ev = max(ev_in_cand, key=lambda m: score[m]) if ev_in_cand else None
    p35 = build_pool(qid, 3.5)
    p30 = build_pool(qid, 3.0)
    j35, app35 = judge_of(qid, p35)
    j30, app30 = judge_of(qid, p30)
    ev_in_35 = [m for m in ev if m in p35]
    ev_in_30 = [m for m in ev if m in p30]
    ev_appr35 = [m for m in ev_in_35 if app35 is not None and p35.index(m) in app35]
    if app35 is None and ev_in_35:
        ev_appr35 = list(ev_in_35)  # fail-open
    ev_appr30 = [m for m in ev_in_30 if app30 is not None and p30.index(m) in app30]
    if app30 is None and ev_in_30:
        ev_appr30 = list(ev_in_30)

    if not ev:
        category = "no_evidence_label"
    elif not ev_in_cand:
        category = "evidence_not_in_top10"
    elif max(score[m] for m in ev_in_cand) < 3.0:
        category = "evidence_below_3.0"
    elif not ev_in_35:
        category = "blocked_between_3.0_and_3.5"
    elif ev_appr35:
        category = "evidence_approved"
    else:
        category = "evidence_in_pool_judge_rejects"

    rows.append({
        "qid": qid,
        "label": q["label"],
        "query": q["q"],
        "evidence": ev,
        "n_candidates": len(cand),
        "top1_memory": cand[0][0] if cand else None,
        "top1_score": round(cand[0][1], 2) if cand else None,
        "top1_is_evidence": bool(cand and cand[0][0] in set(ev)),
        "best_evidence": best_ev,
        "best_evidence_rank": rank.get(best_ev) if best_ev else None,
        "best_evidence_score": round(score[best_ev], 2) if best_ev else None,
        "pool_3.5": p35,
        "pool_3.0": p30,
        "judge_3.5": j35,
        "judge_3.0": j30,
        "evidence_in_pool_3.5": ev_in_35,
        "evidence_in_pool_3.0": ev_in_30,
        "evidence_approved_3.5": ev_appr35,
        "evidence_approved_3.0": ev_appr30,
        "category": category,
    })

# ---------- summaries ----------
def summarize(label_filter=None):
    subset = [r for r in rows if label_filter is None or r["label"] == label_filter]
    n = len(subset)
    return {
        "queries": n,
        "store_has_evidence": sum(1 for r in subset if r["evidence"]),
        "evidence_in_top10": sum(1 for r in subset if r["best_evidence"]),
        "evidence_score_ge_3.5": sum(1 for r in subset if r["best_evidence_score"] is not None and r["best_evidence_score"] >= 3.5),
        "evidence_in_pool_3.5": sum(1 for r in subset if r["evidence_in_pool_3.5"]),
        "evidence_approved_3.5": sum(1 for r in subset if r["evidence_approved_3.5"]),
        "evidence_in_pool_3.0": sum(1 for r in subset if r["evidence_in_pool_3.0"]),
        "evidence_approved_3.0": sum(1 for r in subset if r["evidence_approved_3.0"]),
        "judge_3.5": dict(Counter(r["judge_3.5"] for r in subset)),
        "judge_3.0": dict(Counter(r["judge_3.0"] for r in subset)),
        "categories": dict(Counter(r["category"] for r in subset)),
        "top1_is_evidence": sum(1 for r in subset if r["top1_is_evidence"]),
        "best_evidence_rank": dict(Counter(r["best_evidence_rank"] for r in subset if r["best_evidence_rank"])),
    }


summary_all = summarize()
summary_partial = summarize("partial")
summary_direct = summarize("direct")

# upper bounds for the partial-return simulation
blocked = [r for r in rows if r["evidence_in_pool_3.5"]]
upper_all = 93 + len(blocked)
upper = {
    "current_hits_138": 93,
    "blocked_queries_with_evidence_in_pool": len(blocked),
    "upper_bound_if_all_blocked_return_ge_0.5": {"hit": upper_all, "denominator": 138,
                                                  "rate": round(upper_all / 138, 4)},
    "hits_needed_for_95pct": 132,
    "blocked_supply_vs_needed": {"blocked": len(blocked), "needed": 132 - 93, "surplus": len(blocked) - (132 - 93)},
    "direct_only_upper": {"hit": 93 + summary_direct["evidence_in_pool_3.5"],
                          "rate": round((93 + summary_direct["evidence_in_pool_3.5"]) / 138, 4)},
    "partial_plus_direct_if_39_of_43_ge_0.5": {"hit": 93 + 39, "rate": round((93 + 39) / 138, 4)},
}

out = {
    "note": "Offline funnel for the 45 relevant queries with empty returns. Categories use official evidence labels; "
            "utility >=0.5 is NOT claimed here and needs a separate blind rating round.",
    "pipeline": "rerank top-10 -> threshold 3.5 -> year gate -> batch judge -> top-5 (cap 8 before judge)",
    "summary_all_45": summary_all,
    "summary_partial_39": summary_partial,
    "summary_direct_6": summary_direct,
    "upper_bounds": upper,
    "rows": rows,
}
DUMP(DEV / "p18_q_empty_funnel.json", out)

print("=== 45 empty relevant ===")
print(json.dumps(summary_all, ensure_ascii=False, indent=1))
print("=== 39 partial ===")
print(json.dumps(summary_partial, ensure_ascii=False, indent=1))
print("=== 6 direct ===")
print(json.dumps(summary_direct, ensure_ascii=False, indent=1))
print("=== upper bounds ===")
print(json.dumps(upper, ensure_ascii=False, indent=1))
