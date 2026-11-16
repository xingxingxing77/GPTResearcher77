# -*- coding: utf-8 -*-
"""Evaluate selector fallback policies (S1-S4) for both lenient selector passes."""
import json
import statistics
from collections import defaultdict
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/memory_eval_v4/dev"
LOAD = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))
DUMP = lambda p, o: Path(p).write_text(json.dumps(o, ensure_ascii=False, indent=1), encoding="utf-8")

KEY = LOAD(DEV / "p18_t_selector_key.json")
FIN = {r["entry_id"]: r["final_score"] for r in LOAD(DEV / "p18_r_empty225_final_scores.json")["rows"]}
REFNO = {r["qid"] for r in LOAD(DEV / "p18_r_empty225_final_scores.json")["rows"] if r["final_reference_ok"] == "no"}
BASE = defaultdict(list)
for r in LOAD(DEV / "p18_p_full200_final_scores.json")["rows"]:
    BASE[r["qid"]].append(r["final_score"])

K = defaultdict(dict)
for k in KEY:
    K[k["qid"]][k["label"]] = k
QIDS = sorted(K)
for q in QIDS:
    K[q]["_rank1"] = next(K[q][label] for label in ("A", "B", "C", "D", "E") if K[q][label]["rerank_rank"] == 1)
    K[q]["_top3"] = [K[q][label] for label in ("A", "B", "C", "D", "E") if K[q][label]["rerank_rank"] <= 3]


def entries_for(policy, q, choice):
    sel_entry = K[q].get(choice) if choice in ("A", "B", "C", "D", "E") else None
    rank1 = K[q]["_rank1"]
    top3 = K[q]["_top3"]
    if policy == "S1":
        return [sel_entry] if sel_entry else []
    if policy == "S2":
        return [sel_entry] if sel_entry else [rank1]
    if policy == "S3":
        return [sel_entry] if sel_entry else top3
    if policy == "S4":
        if sel_entry and sel_entry["entry_id"] != rank1["entry_id"]:
            return [sel_entry, rank1]
        return [sel_entry] if sel_entry else [rank1]
    raise ValueError(policy)


def analyze(sel_rows, label):
    out = {"label": label}
    for policy in ("S1", "S2", "S3", "S4"):
        new, useful, useless, zeros = 0, 0, 0, 0
        qmax = {}
        for q in QIDS:
            ents = entries_for(policy, q, sel_rows[q]["choice"])
            scores = [FIN[e["entry_id"]] for e in ents]
            new += len(scores)
            useful += sum(1 for s in scores if s >= 0.5)
            useless += sum(1 for s in scores if s < 0.5)
            zeros += sum(1 for s in scores if s == 0)
            vals = list(BASE.get(q, [])) + scores
            qmax[q] = max(vals) if vals else None
        for q in BASE:
            if q not in K:
                qmax[q] = max(BASE[q])
        def cov(th, exclude_refno=False):
            qs = [q for q in qmax if not (exclude_refno and q in REFNO)]
            hit = sum(1 for q in qs if qmax[q] is not None and qmax[q] >= th)
            return {"hit": hit, "denominator": len(qs), "rate": round(hit / len(qs), 4)}
        # count refno-as-miss explicitly
        def cov_miss(th):
            hit = sum(1 for q in qmax if q not in REFNO and qmax[q] is not None and qmax[q] >= th)
            return {"hit": hit, "denominator": 138, "rate": round(hit / 138, 4)}
        all_scores = [r["final_score"] for r in LOAD(DEV / "p18_p_full200_final_scores.json")["rows"]]
        all_scores += [FIN[e["entry_id"]] for q in QIDS for e in entries_for(policy, q, sel_rows[q]["choice"])]
        out[policy] = {
            "new": new, "useful": useful, "useless": useless, "zeros": zeros,
            "coverage_138": {"ge_0.5": cov(0.5), "ge_0.75": cov(0.75), "eq_1.0": cov(1.0)},
            "coverage_exclude_refno": {"ge_0.5": cov(0.5, True), "ge_0.75": cov(0.75, True)},
            "coverage_refno_as_miss": {"ge_0.5": cov_miss(0.5), "ge_0.75": cov_miss(0.75)},
            "empty_138": {"count": sum(1 for q in qmax if qmax[q] is None),
                          "rate": round(sum(1 for q in qmax if qmax[q] is None) / 138, 4)},
            "entry_all": {
                "entries": len(all_scores),
                "available_rate_ge_0.5": round(sum(1 for s in all_scores if s >= 0.5) / len(all_scores), 4),
                "irrelevant_rate_eq_0": round(sum(1 for s in all_scores if s == 0) / len(all_scores), 4),
                "weighted_mean": round(statistics.mean(all_scores), 4),
            },
        }
    return out


results = {}
paths = [("lenient1", "p18_t_selector_lenient_results.json")] + [
    (f"lenient{i}", f"p18_t_selector_lenient{i}_results.json") for i in range(2, 6)
]
for label, path in paths:
    sel = LOAD(DEV / path)
    sel_rows = {r["qid"]: r for r in sel["rows"]}
    results[label] = analyze(sel_rows, label)
    results[label]["meta"] = sel["meta"]

# distribution summary across passes
summary = {}
for policy in ("S1", "S2", "S3", "S4"):
    for metric, getter in (
        ("coverage_ge_0.5", lambda r: r[policy]["coverage_138"]["ge_0.5"]["rate"]),
        ("coverage_ge_0.75", lambda r: r[policy]["coverage_138"]["ge_0.75"]["rate"]),
        ("entry_available", lambda r: r[policy]["entry_all"]["available_rate_ge_0.5"]),
        ("empty_rate", lambda r: r[policy]["empty_138"]["rate"]),
        ("new_useless", lambda r: r[policy]["useless"]),
    ):
        vals = [getter(results[label]) for label, _ in paths]
        summary[f"{policy}.{metric}"] = {
            "mean": round(statistics.mean(vals), 4),
            "min": round(min(vals), 4), "max": round(max(vals), 4), "values": vals,
        }
results["summary"] = summary

DUMP(DEV / "p18_t_fallback_comparison.json", results)

for label, _ in paths:
    print("==", label)
    for policy in ("S1", "S2", "S3", "S4"):
        r = results[label][policy]
        print(f"  {policy} | cov@.5 {r['coverage_138']['ge_0.5']['hit']}/138={r['coverage_138']['ge_0.5']['rate']:.4f} "
              f"| @.75 {r['coverage_138']['ge_0.75']['rate']:.4f} | empty {r['empty_138']['count']} "
              f"| new {r['new']} useful {r['useful']} useless {r['useless']} "
              f"| entryAvail {r['entry_all']['available_rate_ge_0.5']:.4f} | irr {r['entry_all']['irrelevant_rate_eq_0']:.4f} "
              f"| exclRef {r['coverage_exclude_refno']['ge_0.5']['rate']:.4f} | asMiss {r['coverage_refno_as_miss']['ge_0.5']['rate']:.4f}")
print("\n== summary (5 passes) ==")
for key in ("S2.coverage_ge_0.5", "S2.coverage_ge_0.75", "S2.entry_available", "S2.empty_rate", "S2.new_useless",
            "S3.coverage_ge_0.5", "S3.coverage_ge_0.75", "S3.entry_available", "S3.empty_rate", "S3.new_useless"):
    print(key, results["summary"][key])
