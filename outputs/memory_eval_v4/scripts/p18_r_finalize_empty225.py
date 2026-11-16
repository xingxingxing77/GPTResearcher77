# -*- coding: utf-8 -*-
"""Stage helper for the 225-entry partial-return rating round.

Stages:
  rater2      : validate rater1, build the 25% (56-entry) second-rater package.
  adjudication: validate rater2, build the >=0.25 disagreement package.
  final       : merge rater1 + rater2 + adjudicator into p18_r_empty225_final_scores.json.

No model calls. The rater packages are blind subsets of the already-built input package.
"""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/memory_eval_v4/dev"
HANDOFF = DEV / "handoff"
LOAD = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))
DUMP = lambda p, o: Path(p).write_text(json.dumps(o, ensure_ascii=False, indent=1), encoding="utf-8")
SHA = lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()

INPUT = LOAD(HANDOFF / "utility_scoring_empty225_input.json")
ENTRIES = {e["entry_id"]: e for e in INPUT["entries"]}
RUBRIC = INPUT["rubric"]
KEY = {k["entry_id"]: k for k in LOAD(DEV / "p18_r_empty225_key.json")}
SCORE_VALUES = {0, 0.25, 0.5, 0.75, 1.0}
ACTIONABLE = {"yes", "partially", "no"}


def validate(path, expected_n, label):
    d = LOAD(path)
    rows = d["rows"]
    ids = [r["entry_id"] for r in rows]
    report = {
        "label": label,
        "rows": len(rows),
        "expected": expected_n,
        "ids_subset_of_package": set(ids) <= set(ENTRIES),
        "duplicate_ids": len(ids) - len(set(ids)),
        "bad_score": [r["entry_id"] for r in rows if r.get("score") not in SCORE_VALUES],
        "bad_actionable": [r["entry_id"] for r in rows if r.get("actionable") not in ACTIONABLE],
        "bad_reference_ok": [r["entry_id"] for r in rows if r.get("reference_ok") not in ("yes", "no")],
        "empty_reason": [r["entry_id"] for r in rows if not (r.get("reason") or "").strip()],
        "score_below_1_empty_missing": [
            r["entry_id"] for r in rows if r["score"] < 1 and not (r.get("missing") or "").strip()
        ],
    }
    report["valid"] = (
        report["rows"] == expected_n and report["ids_subset_of_package"]
        and not report["duplicate_ids"] and not report["bad_score"]
        and not report["bad_actionable"] and not report["bad_reference_ok"]
        and not report["empty_reason"]
    )
    if not report["valid"]:
        raise SystemExit(f"invalid {label}: {json.dumps(report, ensure_ascii=False)}")
    return {r["entry_id"]: r for r in rows}, report


def stage_rater2():
    r1, rep = validate(HANDOFF / "utility_scores_empty225_rater1.json", 225, "rater1")
    bands = [0, 0.25, 0.5, 0.75, 1.0]
    counts = {b: sum(1 for eid in r1 if r1[eid]["score"] == b) for b in bands}
    target = 56
    raw = {b: target * counts[b] / len(r1) for b in bands}
    alloc = {b: int(raw[b]) for b in bands}
    remainder = target - sum(alloc.values())
    for b in sorted(bands, key=lambda x: raw[x] - alloc[x], reverse=True)[:remainder]:
        alloc[b] += 1
    chosen = []
    for b in bands:
        pool = sorted((eid for eid in r1 if r1[eid]["score"] == b),
                      key=lambda e: SHA(f"empty225-r2-{b}|" + e))
        chosen += pool[:alloc[b]]
    assert len(chosen) == target, len(chosen)
    chosen.sort(key=lambda e: SHA("empty225-r2-order|" + e))
    rows = [{
        "entry_id": eid,
        "query": ENTRIES[eid]["query"],
        "memory_text": ENTRIES[eid]["memory_text"],
        "reference_answer": ENTRIES[eid]["reference_answer"],
    } for eid in chosen]
    DUMP(HANDOFF / "utility_scoring_empty225_rater2_input.json", {
        "note": "部分返回策略对比实验：第二位复核输入，56 条（25% 抽样），已打乱。"
                "不含查询编号/记忆编号/重排分/证据标签/策略/第一评分。",
        "rubric": RUBRIC,
        "entries": rows,
    })
    DUMP(DEV / "p18_r_empty225_rater2_key.json", [{
        "entry_id": eid, "qid": KEY[eid]["qid"], "memory_id": KEY[eid]["memory_id"],
        "rerank_rank": KEY[eid]["rerank_rank"], "rerank_score": KEY[eid]["rerank_score"],
        "is_evidence": KEY[eid]["is_evidence"], "rater1_score": r1[eid]["score"],
        "stratum": f"score_{r1[eid]['score']}",
    } for eid in chosen])
    print("rater1 valid:", rep["valid"])
    print("rater1 score dist:", counts)
    print("rater2 entries:", len(rows), "| allocation:", alloc)


def stage_adjudication():
    r1, _ = validate(HANDOFF / "utility_scores_empty225_rater1.json", 225, "rater1")
    r2, rep2 = validate(HANDOFF / "utility_scores_empty225_rater2.json", 56, "rater2")
    disputes = []
    for eid in r2:
        s1, s2 = r1[eid]["score"], r2[eid]["score"]
        if abs(s1 - s2) >= 0.25:
            disputes.append((eid, s1, s2))
    disputes.sort(key=lambda x: x[0])
    rows = []
    for eid, s1, s2 in sorted(disputes, key=lambda x: SHA("empty225-adj-order|" + x[0])):
        rows.append({
            "entry_id": eid,
            "query": ENTRIES[eid]["query"],
            "memory_text": ENTRIES[eid]["memory_text"],
            "reference_answer": ENTRIES[eid]["reference_answer"],
            "rater1_score": s1,
            "rater1_reason": r1[eid]["reason"],
            "rater2_score": s2,
            "rater2_reason": r2[eid]["reason"],
        })
    DUMP(HANDOFF / "adjudication_empty225_input.json", {
        "note": "部分返回策略对比实验：只含两位评估员分歧 >=0.25 的条目。"
                "不含查询编号/记忆编号/重排分/证据标签/策略。",
        "rubric": RUBRIC,
        "entries": rows,
    })
    DUMP(DEV / "p18_r_empty225_adjudication_key.json", [{
        "entry_id": eid, "qid": KEY[eid]["qid"], "memory_id": KEY[eid]["memory_id"],
        "rerank_rank": KEY[eid]["rerank_rank"], "rerank_score": KEY[eid]["rerank_score"],
        "is_evidence": KEY[eid]["is_evidence"], "rater1_score": s1, "rater2_score": s2,
    } for eid, s1, s2 in disputes])
    print("rater2 valid:", rep2["valid"])
    print("disagreements:", len(disputes), [eid for eid, _, _ in disputes])


def stage_final():
    r1, _ = validate(HANDOFF / "utility_scores_empty225_rater1.json", 225, "rater1")
    r2, _ = validate(HANDOFF / "utility_scores_empty225_rater2.json", 56, "rater2")
    adj = LOAD(HANDOFF / "adjudication_result_empty225.json")
    adj_rows = {r["entry_id"]: r for r in adj.get("rows", [])}
    dispute_ids = {eid for eid in r2 if abs(r1[eid]["score"] - r2[eid]["score"]) >= 0.25}
    bad = [eid for eid, r in adj_rows.items() if r.get("final_score") not in SCORE_VALUES]
    if set(adj_rows) != dispute_ids or bad:
        raise SystemExit(f"invalid adjudication: ids_match={set(adj_rows) == dispute_ids} bad={bad}")
    final_ref_ok = {eid: r1[eid]["reference_ok"] for eid in r1}
    for eid in r2:
        final_ref_ok[eid] = r2[eid]["reference_ok"]
    for eid, r in adj_rows.items():
        final_ref_ok[eid] = r["reference_ok"]
    rows = []
    for eid in sorted(KEY):
        if eid in adj_rows:
            score, source = adj_rows[eid]["final_score"], "adjudicator"
        elif eid in r2:
            score, source = r1[eid]["score"], "both_agree"
        else:
            score, source = r1[eid]["score"], "rater1"
        rows.append({
            "entry_id": eid, "qid": KEY[eid]["qid"], "memory_id": KEY[eid]["memory_id"],
            "rerank_rank": KEY[eid]["rerank_rank"], "rerank_score": KEY[eid]["rerank_score"],
            "is_evidence": KEY[eid]["is_evidence"], "final_score": score, "score_source": source,
            "final_reference_ok": final_ref_ok[eid],
        })
    DUMP(DEV / "p18_r_empty225_final_scores.json", {
        "note": "Final 225 scores: rater1 for non-rechecked; agreed for rechecked; adjudicator for >=0.25 disputes.",
        "rows": rows,
    })
    print("final rows:", len(rows), "| source:", dict(Counter(r["score_source"] for r in rows)))
    print("score dist:", dict(Counter(r["final_score"] for r in rows)))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("stage", choices=["rater2", "adjudication", "final"])
    args = p.parse_args()
    {"rater2": stage_rater2, "adjudication": stage_adjudication, "final": stage_final}[args.stage]()
