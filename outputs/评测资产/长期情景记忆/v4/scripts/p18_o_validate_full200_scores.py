# -*- coding: utf-8 -*-
"""Validate full-200 rater1 utility scores, compute provisional coverage scorecard,
and build the 25% (29-entry) rater2 stratified re-check package.

Read-only with respect to product code. No model calls. No label generation:
the rater2 package is a subset of the already-delivered rater1 package.
"""
import hashlib
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
HANDOFF = DEV / "handoff"

SCORE_VALUES = {0, 0.25, 0.5, 0.75, 1.0}
ACTIONABLE_VALUES = {"yes", "partially", "no"}
REFERENCE_OK_VALUES = {"yes", "no"}


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def dump(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def sha1(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


inp = load(HANDOFF / "utility_scoring_full200_input.json")
key = load(DEV / "p18_n_full200_key.json")
rat = load(HANDOFF / "utility_scores_full200_rater1.json")
dev = load(DEV / "dev_set_v2.json")
union_key = load(DEV / "p18_l_union_key.json")
union_r1 = {r["entry_id"]: r["score"] for r in load(HANDOFF / "utility_scores_union_rater1.json")["rows"]}
union_r2 = {r["entry_id"]: r["score"] for r in load(HANDOFF / "utility_scores_union_rater2.json")["rows"]}

entries = inp["entries"]
K = {k["entry_id"]: k for k in key}
R = {r["entry_id"]: r["score"] for r in rat["rows"]}
rows = rat["rows"]
qmeta = {q["id"]: q for q in dev["queries"]}
disputed = {q["id"] for q in dev["queries"] if q.get("label_status") == "disputed"}

# ---------- validation ----------
input_ids = [e["entry_id"] for e in entries]
key_ids = [k["entry_id"] for k in key]
rater_ids = [r["entry_id"] for r in rows]
validation = {
    "counts": {
        "input_entries": len(entries),
        "key_entries": len(key),
        "rater_rows": len(rows),
        "distinct_queries_in_key": len({k["qid"] for k in key}),
    },
    "id_sets": {
        "input_equals_key": set(input_ids) == set(key_ids),
        "input_equals_rater": set(input_ids) == set(rater_ids),
        "duplicate_input_ids": len(input_ids) - len(set(input_ids)),
        "duplicate_key_ids": len(key_ids) - len(set(key_ids)),
        "duplicate_rater_ids": len(rater_ids) - len(set(rater_ids)),
        "missing_in_rater": sorted(set(input_ids) - set(rater_ids)),
        "extra_in_rater": sorted(set(rater_ids) - set(input_ids)),
    },
    "field_domains": {
        "bad_score": [r["entry_id"] for r in rows if r.get("score") not in SCORE_VALUES],
        "bad_actionable": [r["entry_id"] for r in rows if r.get("actionable") not in ACTIONABLE_VALUES],
        "bad_reference_ok": [r["entry_id"] for r in rows if r.get("reference_ok") not in REFERENCE_OK_VALUES],
        "empty_reason": [r["entry_id"] for r in rows if not (r.get("reason") or "").strip()],
        "score_below_1_empty_missing": [
            r["entry_id"] for r in rows if r["score"] < 1 and not (r.get("missing") or "").strip()
        ],
    },
    "distributions": {
        "score": dict(Counter(r["score"] for r in rows)),
        "actionable": dict(Counter(r["actionable"] for r in rows)),
        "reference_ok": dict(Counter(r["reference_ok"] for r in rows)),
        "confidence": dict(Counter(r["confidence"] for r in rows)),
        "score_by_is_evidence": {
            f"{ev}|{sc}": n
            for (ev, sc), n in sorted(Counter((K[r["entry_id"]]["is_evidence"], r["score"]) for r in rows).items())
        },
    },
    "known_data_defects": {
        "disputed_queries_excluded": sorted(disputed),
        "disputed_present_in_key": sorted({k["qid"] for k in key} & disputed),
        "d067_entry": [
            {"entry_id": eid, "score": R[eid], "reference_ok": next(r["reference_ok"] for r in rows if r["entry_id"] == eid)}
            for eid, k in K.items() if k["qid"] == "D067"
        ],
        "note": "B077/D067 requires reference_ok=no per handoff; rater1 marked yes. Flagged for adjudication.",
    },
    "verbatim_identity": {
        "memory_equals_reference": sum(1 for e in entries if e["memory_text"].strip() == e["reference_answer"].strip()),
        "memory_is_reference_substring": sum(
            1 for e in entries
            if e["memory_text"].strip() != e["reference_answer"].strip()
            and e["memory_text"].strip() and e["memory_text"].strip() in e["reference_answer"].strip()
        ),
    },
}
validation["valid"] = (
    validation["counts"]["input_entries"] == validation["counts"]["key_entries"] == validation["counts"]["rater_rows"] == 116
    and validation["id_sets"]["input_equals_key"]
    and validation["id_sets"]["input_equals_rater"]
    and not validation["id_sets"]["duplicate_input_ids"]
    and not validation["field_domains"]["bad_score"]
    and not validation["field_domains"]["bad_actionable"]
    and not validation["field_domains"]["bad_reference_ok"]
    and not validation["field_domains"]["empty_reason"]
)
dump(DEV / "p18_o_full200_validation.json", validation)

# ---------- scorecard ----------
relevant = [q["id"] for q in dev["queries"] if q["label"] in ("direct", "partial") and q["id"] not in disputed]
direct = [q["id"] for q in dev["queries"] if q["label"] == "direct" and q["id"] not in disputed]

by_query = defaultdict(list)
for k in key:
    by_query[k["qid"]].append(R[k["entry_id"]])
empty_relevant = [q for q in relevant if q not in by_query]
empty_direct = [q for q in direct if q not in by_query]


def coverage(threshold, query_ids):
    hit = sum(1 for q in query_ids if q in by_query and max(by_query[q]) >= threshold)
    return {"hit": hit, "denominator": len(query_ids), "rate": round(hit / len(query_ids), 4)}


scores = [R[k["entry_id"]] for k in key]
entry_stats = {
    "entries": len(scores),
    "available_ge_0.5": sum(1 for s in scores if s >= 0.5),
    "available_rate_ge_0.5": round(sum(1 for s in scores if s >= 0.5) / len(scores), 4),
    "complete_eq_1.0": sum(1 for s in scores if s == 1.0),
    "complete_rate_eq_1.0": round(sum(1 for s in scores if s == 1.0) / len(scores), 4),
    "irrelevant_eq_0": sum(1 for s in scores if s == 0),
    "irrelevant_rate_eq_0": round(sum(1 for s in scores if s == 0) / len(scores), 4),
    "weighted_mean": round(statistics.mean(scores), 4),
}
old_evidence_hit = {
    "hit": sum(1 for q in direct if q in {k["qid"] for k in key if k["is_evidence"]}),
    "denominator": len(direct),
}
old_evidence_hit["rate"] = round(old_evidence_hit["hit"] / old_evidence_hit["denominator"], 4)

metrics = {
    "input": {
        "raters": "rater1-full200 only (provisional; rater2 pending)",
        "rows": len(rows),
        "key_queries": len(by_query),
        "relevant_queries_138": len(relevant),
        "direct_queries_99": len(direct),
    },
    "confirmed_denominator": {
        "primary": 138,
        "sensitivity": 99,
        "decided_on": "2026-11-10",
        "note": "User confirmed 138 (all relevant queries: 99 direct + 39 partial, D052/D063 excluded) as the primary "
                "coverage denominator; 99 direct-only is sensitivity only.",
    },
    "scorecard_denominator_138": {
        "coverage_ge_0.5": coverage(0.5, relevant),
        "coverage_ge_0.75": coverage(0.75, relevant),
        "coverage_eq_1.0": coverage(1.0, relevant),
        "empty_return": {"count": len(empty_relevant), "denominator": len(relevant),
                         "rate": round(len(empty_relevant) / len(relevant), 4)},
        "empty_by_label": dict(Counter(qmeta[q]["label"] for q in empty_relevant)),
    },
    "sensitivity_denominator_99_direct_only": {
        "coverage_ge_0.5": coverage(0.5, direct),
        "coverage_ge_0.75": coverage(0.75, direct),
        "coverage_eq_1.0": coverage(1.0, direct),
        "empty_return": {"count": len(empty_direct), "denominator": len(direct),
                         "rate": round(len(empty_direct) / len(direct), 4)},
        "empty_queries": sorted(empty_direct),
    },
    "per_label_138": {
        "direct": {
            "count": len(direct),
            "coverage_ge_0.5": coverage(0.5, direct),
            "empty": {"count": len(empty_direct), "rate": round(len(empty_direct) / len(direct), 4)},
        },
        "partial": {
            "count": len(relevant) - len(direct),
            "coverage_ge_0.5": coverage(0.5, [q for q in relevant if q not in set(direct)]),
            "empty": {"count": len(empty_relevant) - len(empty_direct),
                      "rate": round((len(empty_relevant) - len(empty_direct)) / (len(relevant) - len(direct)), 4)},
        },
    },
    "entry_level_116": entry_stats,
    "old_evidence_hit_direct": old_evidence_hit,
    "targets_from_handoff_section6": {
        "coverage_ge_0.5": 0.95,
        "coverage_ge_0.75": 0.90,
        "entry_available_ge_0.5": 0.90,
        "irrelevant_eq_0": 0.05,
        "old_evidence_hit": 0.92,
        "empty_return": 0.10,
    },
    "target_check_138": {
        "coverage_ge_0.5": coverage(0.5, relevant)["rate"] >= 0.95,
        "coverage_ge_0.75": coverage(0.75, relevant)["rate"] >= 0.90,
        "entry_available_ge_0.5": entry_stats["available_rate_ge_0.5"] >= 0.90,
        "irrelevant_eq_0": entry_stats["irrelevant_rate_eq_0"] <= 0.05,
        "old_evidence_hit": old_evidence_hit["rate"] >= 0.92,
        "empty_return": len(empty_relevant) / len(relevant) <= 0.10,
    },
    "sub1_entries": {
        "count": sum(1 for s in scores if s < 1.0),
        "non_evidence": [eid for eid in K if not K[eid]["is_evidence"]],
        "evidence_below_1": [
            {"entry_id": eid, "qid": K[eid]["qid"], "score": R[eid]}
            for eid in K if K[eid]["is_evidence"] and R[eid] < 1.0
        ],
    },
    "d067_sensitivity": {
        "administrative_reference_ok_override": {"B077": "no"},
        "administrative_note": "Handoff section 7 requires D067 reference_ok=no; rater1 marked yes because the blind "
                               "reference text only shows the 3.2% figure. Raw rater file is not modified; the override "
                               "is applied in the final analysis only.",
        "exclude_D067_from_denominator": {
            "coverage_ge_0.5_138_to_137": coverage(0.5, [q for q in relevant if q != "D067"]),
            "coverage_ge_0.5_99_to_98": coverage(0.5, [q for q in direct if q != "D067"]),
            "empty_137": round(len(empty_relevant) / (len(relevant) - 1), 4),
        },
        "count_D067_as_miss": {
            "coverage_ge_0.5_138": {"hit": coverage(0.5, relevant)["hit"] - 1, "denominator": len(relevant),
                                    "rate": round((coverage(0.5, relevant)["hit"] - 1) / len(relevant), 4)},
            "coverage_ge_0.5_99": {"hit": coverage(0.5, direct)["hit"] - 1, "denominator": len(direct),
                                   "rate": round((coverage(0.5, direct)["hit"] - 1) / len(direct), 4)},
        },
    },
    "notes": [
        "Provisional: rater1 only, no second review or adjudication yet.",
        "84/116 memory_text is verbatim identical to reference_answer (evidence summary = reference); "
        "entry-level availability is therefore structurally inflated and should not be quoted alone.",
        "All 93 non-empty queries are direct queries; all 39 partial queries return empty.",
        "Coverage@0.5 equals old evidence hit on direct queries (93/99); no query is newly covered by a 0.5 non-evidence entry.",
        "D128 is the only query whose top entry scores below 1.0 (0.75/0.5/0.5), hence coverage@1.0 = 92.",
        "Rating ruler differs from reports 17/18/19: full200 uses reference_answer (official evidence summary) + original "
        "summary text; reports 17/18/19 use must_have_facts (Oracle checklist) + enriched text. Absolute rates are not comparable.",
    ],
}
dump(DEV / "p18_o_full200_metrics_rater1.json", metrics)

# ---------- cross-round consistency vs union re-label (enriched text) ----------
union_base = {}
for k in union_key:
    if k["in_baseline_top5"]:
        union_base[(k["qid"], k["memory_id"])] = (union_r1[k["entry_id"]] + union_r2[k["entry_id"]]) / 2
full_pair = {(K[eid]["qid"], K[eid]["memory_id"]): R[eid] for eid in K}
overlap = [p for p in full_pair if p in union_base]
diffs = [full_pair[p] - union_base[p] for p in overlap]
cross = {
    "overlap_entries": len(overlap),
    "full200_mean_original_text": round(statistics.mean(full_pair[p] for p in overlap), 4),
    "union_mean_enriched_text": round(statistics.mean(union_base[p] for p in overlap), 4),
    "mean_diff_full_minus_union": round(statistics.mean(diffs), 4),
    "full200_higher": sum(1 for d in diffs if d > 0),
    "equal": sum(1 for d in diffs if d == 0),
    "full200_lower": sum(1 for d in diffs if d < 0),
    "diff_distribution": {str(k): v for k, v in sorted(Counter(round(d, 2) for d in diffs).items())},
    "note": "Same (query, memory) pairs; union re-label used enriched text + must_have_facts (Oracle checklist) as reference, "
            "full200 uses original summary + reference_answer (official evidence summary). Absolute complete/available rates "
            "are therefore not comparable across the two rounds; the gap mixes text form and reference standard.",
}
dump(DEV / "p18_o_full200_cross_round_consistency.json", cross)

# ---------- rater2: 29-entry stratified re-check package ----------
low_score = [eid for eid in K if R[eid] < 1.0]
one_score = sorted((eid for eid in K if R[eid] == 1.0), key=lambda eid: sha1("rater2|" + eid))
rater2_ids = low_score + one_score[: 29 - len(low_score)]
assert len(rater2_ids) == 29, len(rater2_ids)
rater2_ids.sort(key=lambda eid: sha1("rater2-order|" + eid))

idx = {e["entry_id"]: e for e in entries}
rater2_rows = [
    {"entry_id": eid, "query": idx[eid]["query"], "memory_text": idx[eid]["memory_text"],
     "reference_answer": idx[eid]["reference_answer"]}
    for eid in rater2_ids
]
dump(HANDOFF / "utility_scoring_full200_rater2_input.json", {
    "note": "全量基线第二位复核输入：29 条（25% 抽样），已打乱。"
            "不含证据标签/组别/记忆编号/第一评分。",
    "rubric": inp["rubric"],
    "entries": rater2_rows,
})
dump(DEV / "p18_o_full200_rater2_key.json", [
    {"entry_id": eid, "qid": K[eid]["qid"], "memory_id": K[eid]["memory_id"],
     "is_evidence": K[eid]["is_evidence"], "rater1_score": R[eid],
     "stratum": "score_lt_1" if R[eid] < 1.0 else "score_eq_1"}
    for eid in rater2_ids
])

print("validation.valid:", validation["valid"])
print("rater2 sample:", len(rater2_ids),
      "| low-score:", sum(1 for e in rater2_ids if R[e] < 1.0),
      "| one-score:", sum(1 for e in rater2_ids if R[e] == 1.0))
print("coverage@0.5 138:", metrics["scorecard_denominator_138"]["coverage_ge_0.5"])
print("coverage@0.5 99:", metrics["sensitivity_denominator_99_direct_only"]["coverage_ge_0.5"])
print("entry available 116:", entry_stats["available_rate_ge_0.5"], "| mean:", entry_stats["weighted_mean"])
print("empty 138:", metrics["scorecard_denominator_138"]["empty_return"])
print("old hit:", old_evidence_hit)
print("cross-round overlap:", cross["overlap_entries"], "mean diff:", cross["mean_diff_full_minus_union"])
