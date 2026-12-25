# -*- coding: utf-8 -*-
"""Evaluate the best-partial-answer selector against the 225 final utility scores."""
import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
LOAD = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))
DUMP = lambda p, o: Path(p).write_text(json.dumps(o, ensure_ascii=False, indent=1), encoding="utf-8")

RES_PATH = Path(sys.argv[1]) if len(sys.argv) > 1 else DEV / "p18_t_selector_results.json"
OUT_PATH = Path(sys.argv[2]) if len(sys.argv) > 2 else DEV / "p18_t_selector_evaluation.json"
sel = LOAD(RES_PATH)
key = LOAD(DEV / "p18_t_selector_key.json")
fin = {r["entry_id"]: r for r in LOAD(DEV / "p18_r_empty225_final_scores.json")["rows"]}
base_rows = LOAD(DEV / "p18_p_full200_final_scores.json")["rows"]
sim = {r["policy"]: r for r in LOAD(DEV / "p18_s_partial_return_simulation.json")["results"]}

base = defaultdict(list)
for r in base_rows:
    base[r["qid"]].append(r["final_score"])

K = defaultdict(dict)
for k in key:
    K[k["qid"]][k["label"]] = k

sel_rows = {r["qid"]: r for r in sel["rows"]}
qids = sorted(K)


def evaluate(confidence_filter=None):
    selected, useful, useless, zeros = 0, 0, 0, 0
    none = 0
    missed = 0          # none but a >=0.5 candidate exists
    correct_none = 0    # none and best <0.5
    wrong_low = 0       # selected <0.5 while a >=0.5 candidate exists
    selected_best = 0
    new_entries = []
    qmax = {}
    for q in qids:
        r = sel_rows[q]
        cands = K[q]
        best = max(c["final_score"] for c in cands.values())
        choice = r["choice"]
        conf = r["confidence"]
        use = choice in ("A", "B", "C", "D", "E") and (confidence_filter is None or conf in confidence_filter)
        if use:
            c = cands[choice]
            selected += 1
            s = c["final_score"]
            new_entries.append(s)
            if s >= 0.5:
                useful += 1
            else:
                useless += 1
                if best >= 0.5:
                    wrong_low += 1
            if s == 0:
                zeros += 1
            if s == best:
                selected_best += 1
            qmax[q] = max(list(base.get(q, [])) + [s])
        else:
            none += 1
            if best >= 0.5:
                missed += 1
            else:
                correct_none += 1
            qmax[q] = max(base.get(q, [])) if base.get(q) else None
    # existing non-empty queries not in the 45 (the 93 hits) keep their base max
    for q in base:
        if q not in K:
            qmax[q] = max(base[q])
    def cov(th):
        hit = sum(1 for q in qmax if qmax[q] is not None and qmax[q] >= th)
        return {"hit": hit, "denominator": 138, "rate": round(hit / 138, 4)}
    all_scores = [r["final_score"] for r in base_rows] + new_entries
    return {
        "confidence_filter": list(confidence_filter) if confidence_filter else "all",
        "selected": selected, "none": none,
        "selected_useful": useful, "selected_useless": useless, "selected_zeros": zeros,
        "precision": round(useful / selected, 4) if selected else None,
        "missed_none_with_useful": missed, "correct_none": correct_none,
        "wrong_low": wrong_low, "selected_best": selected_best,
        "coverage_138": {"ge_0.5": cov(0.5), "ge_0.75": cov(0.75), "eq_1.0": cov(1.0)},
        "empty_138": {"count": sum(1 for q in qmax if qmax[q] is None),
                      "rate": round(sum(1 for q in qmax if qmax[q] is None) / 138, 4)},
        "entry_all": {
            "entries": len(all_scores),
            "available_rate_ge_0.5": round(sum(1 for s in all_scores if s >= 0.5) / len(all_scores), 4),
            "irrelevant_rate_eq_0": round(sum(1 for s in all_scores if s == 0) / len(all_scores), 4),
            "weighted_mean": round(statistics.mean(all_scores), 4),
        },
    }


results = {
    "selector_all": evaluate(None),
    "selector_high_only": evaluate({"高"}),
    "selector_high_medium": evaluate({"高", "中"}),
    "choice_dist": dict(Counter(sel_rows[q]["choice"] for q in qids)),
    "confidence_dist": dict(Counter(sel_rows[q]["confidence"] for q in qids)),
    "baselines": {
        "P1_top1": sim["P1_top1"],
        "P2_top3": sim["P2_top3"],
        "P7_oracle_best_top5": sim["P7_oracle_best_top5"],
    },
    "usage": sel["meta"]["usage"],
}
DUMP(OUT_PATH, results)

print(f"{'variant':22} {'sel':>4} {'none':>5} {'useful':>7} {'prec':>7} {'missed':>7} {'wrongLow':>9} {'best':>5} {'cov@.5':>8} {'cov@.75':>8} {'entryAvail':>10} {'entryIrr':>9}")
for name in ("selector_all", "selector_high_medium", "selector_high_only"):
    r = results[name]
    print(f"{name:22} {r['selected']:4d} {r['none']:5d} {r['selected_useful']:7d} "
          f"{str(r['precision']):>7} {r['missed_none_with_useful']:7d} {r['wrong_low']:9d} {r['selected_best']:5d} "
          f"{r['coverage_138']['ge_0.5']['rate']:8.4f} {r['coverage_138']['ge_0.75']['rate']:8.4f} "
          f"{r['entry_all']['available_rate_ge_0.5']:10.4f} {r['entry_all']['irrelevant_rate_eq_0']:9.4f}")
print("choices:", results["choice_dist"], "| confidence:", results["confidence_dist"])
