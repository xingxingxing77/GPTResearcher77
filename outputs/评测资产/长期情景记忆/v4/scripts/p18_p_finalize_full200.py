# -*- coding: utf-8 -*-
"""Finalize the full-200 utility scorecard.

Steps:
1. validate rater2 (29 rows).
2. list rater1/rater2 disagreements >= 0.25 and build the adjudication input package.
3. compute scorecard scenarios: rater1-only, all-disputes-take-rater2, per-entry min/max,
   and (if present) adjudicated final.
4. flag reference_ok=no entries and compute data-defect sensitivity.

No model calls. No product code changes.
"""
import hashlib
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
HANDOFF = DEV / "handoff"

LOAD = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))
DUMP = lambda p, o: Path(p).write_text(json.dumps(o, ensure_ascii=False, indent=1), encoding="utf-8")
SHA = lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()

inp = LOAD(HANDOFF / "utility_scoring_full200_input.json")
entries = {e["entry_id"]: e for e in inp["entries"]}
rubric = inp["rubric"]
key = LOAD(DEV / "p18_n_full200_key.json")
K = {k["entry_id"]: k for k in key}
r1_rows = LOAD(HANDOFF / "utility_scores_full200_rater1.json")["rows"]
r2_rows = LOAD(HANDOFF / "utility_scores_full200_rater2.json")["rows"]
r1 = {r["entry_id"]: r for r in r1_rows}
r2 = {r["entry_id"]: r for r in r2_rows}
r2_key = LOAD(DEV / "p18_o_full200_rater2_key.json")
R2K = {x["entry_id"]: x for x in r2_key}
dev = LOAD(DEV / "dev_set_v2.json")
qmeta = {q["id"]: q for q in dev["queries"]}
disputed_q = {q["id"] for q in dev["queries"] if q.get("label_status") == "disputed"}
relevant = [q["id"] for q in dev["queries"] if q["label"] in ("direct", "partial") and q["id"] not in disputed_q]
direct = [q["id"] for q in dev["queries"] if q["label"] == "direct" and q["id"] not in disputed_q]
SCORE_VALUES = {0, 0.25, 0.5, 0.75, 1.0}

# ---------- rater2 validation ----------
r2_ids = [r["entry_id"] for r in r2_rows]
r2_validation = {
    "rows": len(r2_rows),
    "ids_match_package": set(r2_ids) == set(R2K),
    "duplicate_ids": len(r2_ids) - len(set(r2_ids)),
    "bad_score": [r["entry_id"] for r in r2_rows if r.get("score") not in SCORE_VALUES],
    "bad_actionable": [r["entry_id"] for r in r2_rows if r.get("actionable") not in ("yes", "partially", "no")],
    "bad_reference_ok": [r["entry_id"] for r in r2_rows if r.get("reference_ok") not in ("yes", "no")],
    "empty_reason": [r["entry_id"] for r in r2_rows if not (r.get("reason") or "").strip()],
    "score_below_1_empty_missing": [
        r["entry_id"] for r in r2_rows if r["score"] < 1 and not (r.get("missing") or "").strip()
    ],
    "score_distribution": dict(Counter(r["score"] for r in r2_rows)),
    "reference_ok_distribution": dict(Counter(r["reference_ok"] for r in r2_rows)),
}
r2_validation["valid"] = (
    r2_validation["rows"] == 29
    and r2_validation["ids_match_package"]
    and not r2_validation["duplicate_ids"]
    and not r2_validation["bad_score"]
    and not r2_validation["bad_actionable"]
    and not r2_validation["bad_reference_ok"]
    and not r2_validation["empty_reason"]
)

# ---------- disagreements ----------
disputes = []
for eid in r2_ids:
    s1, s2 = r1[eid]["score"], r2[eid]["score"]
    if abs(s1 - s2) >= 0.25:
        disputes.append({
            "entry_id": eid,
            "qid": K[eid]["qid"],
            "memory_id": K[eid]["memory_id"],
            "is_evidence": K[eid]["is_evidence"],
            "rater1_score": s1,
            "rater2_score": s2,
            "delta_r2_minus_r1": round(s2 - s1, 2),
            "rater1_reference_ok": r1[eid]["reference_ok"],
            "rater2_reference_ok": r2[eid]["reference_ok"],
        })
disputes.sort(key=lambda x: x["entry_id"])

# adjudication input package (blind: no qid/memory_id/is_evidence/scores from key)
adj_rows = []
for d in sorted(disputes, key=lambda x: SHA("adj-order|" + x["entry_id"])):
    eid = d["entry_id"]
    adj_rows.append({
        "entry_id": eid,
        "query": entries[eid]["query"],
        "memory_text": entries[eid]["memory_text"],
        "reference_answer": entries[eid]["reference_answer"],
        "rater1_score": r1[eid]["score"],
        "rater1_reason": r1[eid]["reason"],
        "rater2_score": r2[eid]["score"],
        "rater2_reason": r2[eid]["reason"],
    })
DUMP(HANDOFF / "adjudication_full200_input.json", {
    "note": "全量基线第三人裁定输入：只含两位评估员分歧 >=0.25 的条目。不含证据标签/组别/记忆编号。",
    "rubric": rubric,
    "entries": adj_rows,
})
DUMP(DEV / "p18_p_full200_adjudication_key.json", [
    {
        "entry_id": d["entry_id"], "qid": d["qid"], "memory_id": d["memory_id"],
        "is_evidence": d["is_evidence"], "rater1_score": d["rater1_score"], "rater2_score": d["rater2_score"],
    }
    for d in disputes
])

# ---------- scorecard helpers ----------
def scorecard(scores):
    byq = defaultdict(list)
    for eid in K:
        byq[K[eid]["qid"]].append(scores[eid])

    def cov(th, qids):
        hit = sum(1 for q in qids if q in byq and max(byq[q]) >= th)
        return {"hit": hit, "denominator": len(qids), "rate": round(hit / len(qids), 4)}

    vals = [scores[eid] for eid in K]
    empty_rel = [q for q in relevant if q not in byq]
    empty_dir = [q for q in direct if q not in byq]
    ev_hit = {k["qid"] for k in key if k["is_evidence"]}
    return {
        "coverage_138": {"ge_0.5": cov(0.5, relevant), "ge_0.75": cov(0.75, relevant), "eq_1.0": cov(1.0, relevant),
                         "empty": {"count": len(empty_rel), "rate": round(len(empty_rel) / len(relevant), 4)}},
        "coverage_99": {"ge_0.5": cov(0.5, direct), "ge_0.75": cov(0.75, direct), "eq_1.0": cov(1.0, direct),
                        "empty": {"count": len(empty_dir), "rate": round(len(empty_dir) / len(direct), 4)}},
        "entry": {
            "available_ge_0.5": sum(1 for v in vals if v >= 0.5),
            "available_rate_ge_0.5": round(sum(1 for v in vals if v >= 0.5) / len(vals), 4),
            "complete_eq_1.0": sum(1 for v in vals if v == 1.0),
            "complete_rate_eq_1.0": round(sum(1 for v in vals if v == 1.0) / len(vals), 4),
            "irrelevant_eq_0": sum(1 for v in vals if v == 0),
            "irrelevant_rate_eq_0": round(sum(1 for v in vals if v == 0) / len(vals), 4),
            "weighted_mean": round(statistics.mean(vals), 4),
        },
        "old_evidence_hit": {"hit": sum(1 for q in direct if q in ev_hit), "denominator": len(direct),
                             "rate": round(sum(1 for q in direct if q in ev_hit) / len(direct), 4)},
    }

# ---------- scenarios ----------
r1_scores = {eid: r1[eid]["score"] for eid in K}
scenarios = {"rater1_only": scorecard(r1_scores)}
scenarios["all_disputes_take_rater2"] = scorecard({
    eid: (r2[eid]["score"] if eid in r2 and abs(r1[eid]["score"] - r2[eid]["score"]) >= 0.25 else r1[eid]["score"])
    for eid in K
})
scenarios["per_entry_min"] = scorecard({
    eid: (min(r1[eid]["score"], r2[eid]["score"]) if eid in r2 and abs(r1[eid]["score"] - r2[eid]["score"]) >= 0.25
          else r1[eid]["score"])
    for eid in K
})
scenarios["per_entry_max"] = scorecard({
    eid: (max(r1[eid]["score"], r2[eid]["score"]) if eid in r2 and abs(r1[eid]["score"] - r2[eid]["score"]) >= 0.25
          else r1[eid]["score"])
    for eid in K
})

# adjudicated final if present
adj_path = HANDOFF / "adjudication_result_full200.json"
adjudication = None
final_scores = None
adj_rows_in = None
if adj_path.exists():
    adj = LOAD(adj_path)
    adj_rows_in = {r["entry_id"]: r for r in adj.get("rows", [])}
    dispute_ids = {d["entry_id"] for d in disputes}
    adj_validation = {
        "rows": len(adj_rows_in),
        "ids_match_disputes": set(adj_rows_in) == dispute_ids,
        "bad_final_score": [eid for eid, r in adj_rows_in.items() if r.get("final_score") not in SCORE_VALUES],
        "bad_reference_ok": [eid for eid, r in adj_rows_in.items() if r.get("reference_ok") not in ("yes", "no")],
        "empty_reason": [eid for eid, r in adj_rows_in.items() if not (r.get("reason") or "").strip()],
    }
    adj_validation["valid"] = (
        adj_validation["ids_match_disputes"] and not adj_validation["bad_final_score"]
        and not adj_validation["bad_reference_ok"] and not adj_validation["empty_reason"]
    )
    adjudication = adj_validation
    if adj_validation["valid"]:
        final_scores = dict(r1_scores)
        for eid, r in adj_rows_in.items():
            final_scores[eid] = r["final_score"]
        scenarios["adjudicated_final"] = scorecard(final_scores)
else:
    adjudication = {"status": "missing", "expected_path": str(adj_path)}

# ---------- final reference_ok flags ----------
# Start from rater1, overlay rater2 on the 29 reviewed entries, then overlay adjudicator
# on the 5 disputes. D067/B077 is an administrative no per handoff section 7.
final_ref_ok = {eid: r1[eid]["reference_ok"] for eid in K}
for eid in r2_ids:
    final_ref_ok[eid] = r2[eid]["reference_ok"]
if adjudication and adjudication.get("valid") and adj_rows_in:
    for eid, r in adj_rows_in.items():
        final_ref_ok[eid] = r["reference_ok"]
final_ref_ok["B077"] = "no"

ref_no = []
for eid in K:
    if final_ref_ok[eid] == "no":
        if adj_rows_in and eid in adj_rows_in:
            source = "adjudicator"
        elif eid == "B077":
            source = "administrative_D067"
        elif eid in r2_ids:
            source = "rater2"
        else:
            source = "rater1"
        ref_no.append({
            "entry_id": eid, "qid": K[eid]["qid"], "memory_id": K[eid]["memory_id"],
            "is_evidence": K[eid]["is_evidence"], "final_reference_ok": "no",
            "source": source, "score_rater1": r1[eid]["score"],
            "score_rater2": r2[eid]["score"] if eid in r2 else None,
            "score_final": final_scores[eid] if final_scores is not None else r1[eid]["score"],
            "reason": (adj_rows_in[eid]["reason"] if adj_rows_in and eid in adj_rows_in
                       else r2[eid]["reason"] if eid in r2 else "handoff section 7 administrative flag"),
        })
d067 = [x for x in ref_no if x["qid"] == "D067"]
ref_no_qids = sorted({x["qid"] for x in ref_no})

# final per-entry score table (audit trail)
if final_scores is not None:
    final_rows = []
    for eid in K:
        if adj_rows_in and eid in adj_rows_in:
            src = "adjudicator"
        elif eid in r2_ids:
            src = "both_agree"
        else:
            src = "rater1"
        final_rows.append({
            "entry_id": eid, "qid": K[eid]["qid"], "memory_id": K[eid]["memory_id"],
            "is_evidence": K[eid]["is_evidence"], "final_score": final_scores[eid],
            "score_source": src, "final_reference_ok": final_ref_ok[eid],
        })
    DUMP(DEV / "p18_p_full200_final_scores.json", {
        "note": "Final per-entry scores: rater1 for non-reviewed; agreed score for reviewed; adjudicator for "
                ">=0.25 disputes. D067/B077 final_reference_ok=no per handoff section 7.",
        "rows": final_rows,
    })

# ---------- data-defect sensitivity (D067 + rater2 reference_ok=no queries) ----------
byq = defaultdict(list)
for eid in K:
    byq[K[eid]["qid"]].append(r1_scores[eid])
def defect_sens(defect_qids):
    rel = [q for q in relevant if q not in defect_qids]
    dir_ = [q for q in direct if q not in defect_qids]
    hit_rel = sum(1 for q in rel if q in byq and max(byq[q]) >= 0.5)
    hit_dir = sum(1 for q in dir_ if q in byq and max(byq[q]) >= 0.5)
    miss_rel = sum(1 for q in relevant if q in byq and max(byq[q]) >= 0.5 and q not in defect_qids)
    miss_dir = sum(1 for q in direct if q in byq and max(byq[q]) >= 0.5 and q not in defect_qids)
    return {
        "defect_queries": sorted(defect_qids),
        "exclude_from_denominator": {
            "coverage_138_to": {"hit": hit_rel, "denominator": len(rel), "rate": round(hit_rel / len(rel), 4)},
            "coverage_99_to": {"hit": hit_dir, "denominator": len(dir_), "rate": round(hit_dir / len(dir_), 4)},
        },
        "count_as_miss": {
            "coverage_138": {"hit": miss_rel, "denominator": len(relevant), "rate": round(miss_rel / len(relevant), 4)},
            "coverage_99": {"hit": miss_dir, "denominator": len(direct), "rate": round(miss_dir / len(direct), 4)},
        },
    }

metrics = {
    "status": "adjudicated_final" if final_scores is not None else "provisional_pending_adjudication",
    "confirmed_denominator": {"primary": 138, "sensitivity": 99, "decided_on": "2026-11-10"},
    "rater2_validation": r2_validation,
    "adjudication": adjudication,
    "disagreements": disputes,
    "scenarios": scenarios,
    "reference_ok_no": {"entries": ref_no, "d067_entry": d067, "queries": ref_no_qids},
    "data_defect_sensitivity": {
        "d067_only": defect_sens({"D067"}),
        "non_d067_reference_no_queries": defect_sens(set(ref_no_qids) - {"D067"}),
        "all_reference_no_queries": defect_sens(set(ref_no_qids)),
    },
    "targets": {
        "coverage_138_ge_0.5": 0.95, "coverage_138_ge_0.75": 0.90, "entry_available_ge_0.5": 0.90,
        "irrelevant_eq_0": 0.05, "old_evidence_hit": 0.92, "empty_138": 0.10,
    },
    "notes": [
        "All 5 disagreements sit on queries that already have another 1.0 evidence entry; coverage@0.5/0.75/1.0 is "
        "unchanged across rater1-only, rater2-for-disputes, min/max, and adjudicated scenarios.",
        "Adjudicated final: B024=0.5, B073=0.25, B092=0.75, B104=0.25, B114=1.0. Only B092 moves vs rater1 (+0.25); "
        "the other four match rater1.",
        "Rater2 flagged 4 entries as reference_ok=no (B110/B005 D183, B114 D004, B073 D023). The adjudicator kept "
        "B114/D004 as reference_ok=yes (the contradictory passage is about a different topic). Final reference_ok=no "
        "queries: D183 (rater2), D023 (adjudicator), D067 (administrative).",
        "D052/D063 remain excluded as disputed; D183/D023/D067 stay in the primary 138 denominator with a separate "
        "data-defect flag and sensitivity, per user decision 2026-11-10.",
        "Entry-level availability remains structurally inflated: 84/116 memory texts are verbatim identical to the reference.",
    ],
}
DUMP(DEV / "p18_p_full200_finalization.json", metrics)

print("rater2 valid:", r2_validation["valid"])
print("disagreements:", len(disputes), [d["entry_id"] for d in disputes])
print("adjudication:", adjudication.get("status", adjudication.get("valid")))
for name, sc in scenarios.items():
    print(name, "| cov138@0.5:", sc["coverage_138"]["ge_0.5"]["rate"],
          "| cov99@0.5:", sc["coverage_99"]["ge_0.5"]["rate"],
          "| entry_avail:", sc["entry"]["available_rate_ge_0.5"],
          "| mean:", sc["entry"]["weighted_mean"])
print("reference_ok=no queries:", ref_no_qids)
print("defect sensitivity all:", metrics["data_defect_sensitivity"]["all_reference_no_queries"])
