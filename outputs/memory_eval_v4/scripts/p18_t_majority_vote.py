# -*- coding: utf-8 -*-
"""Majority vote across the 5 lenient selector passes, with rank1/top3 fallback."""
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/memory_eval_v4/dev"
LOAD = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))
DUMP = lambda p, o: Path(p).write_text(json.dumps(o, ensure_ascii=False, indent=1), encoding="utf-8")

PATHS = ["p18_t_selector_lenient_results.json"] + [f"p18_t_selector_lenient{i}_results.json" for i in range(2, 6)]
choices = defaultdict(list)
for p in PATHS:
    for r in LOAD(DEV / p)["rows"]:
        choices[r["qid"]].append(r["choice"])

KEY = LOAD(DEV / "p18_t_selector_key.json")
FIN = {r["entry_id"]: r["final_score"] for r in LOAD(DEV / "p18_r_empty225_final_scores.json")["rows"]}
REFNO = {r["qid"] for r in LOAD(DEV / "p18_r_empty225_final_scores.json")["rows"] if r["final_reference_ok"] == "no"}
BASE = defaultdict(list)
for r in LOAD(DEV / "p18_p_full200_final_scores.json")["rows"]:
    BASE[r["qid"]].append(r["final_score"])

K = defaultdict(dict)
for k in KEY:
    K[k["qid"]][k["label"]] = k
for q in K:
    K[q]["_rank1"] = next(K[q][label] for label in ("A", "B", "C", "D", "E") if K[q][label]["rerank_rank"] == 1)
    K[q]["_top3"] = [K[q][label] for label in ("A", "B", "C", "D", "E") if K[q][label]["rerank_rank"] <= 3]


def majority(q):
    cs = [c for c in choices[q] if c in ("A", "B", "C", "D", "E")]
    if not cs:
        return None
    choice, n = Counter(cs).most_common(1)[0]
    return choice if n >= 2 else None


def evaluate(fallback):
    new = useful = useless = zeros = 0
    qmax = {}
    selected = none = missed = wrong = best_pick = 0
    for q in K:
        m = majority(q)
        if m:
            selected += 1
            ents = [K[q][m]]
            best = max(FIN[k["entry_id"]] for k in K[q].values() if "entry_id" in k)
            if FIN[K[q][m]["entry_id"]] == best:
                best_pick += 1
            if FIN[K[q][m]["entry_id"]] < 0.5 and best >= 0.5:
                wrong += 1
        else:
            none += 1
            best = max(FIN[k["entry_id"]] for k in K[q].values() if "entry_id" in k)
            if best >= 0.5:
                missed += 1
            ents = [K[q]["_rank1"]] if fallback == "rank1" else K[q]["_top3"]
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

    def miss(th):
        hit = sum(1 for q in qmax if q not in REFNO and qmax[q] is not None and qmax[q] >= th)
        return {"hit": hit, "denominator": 138, "rate": round(hit / 138, 4)}

    all_scores = [r["final_score"] for r in LOAD(DEV / "p18_p_full200_final_scores.json")["rows"]]
    all_scores += [FIN[e["entry_id"]] for q in K for e in (
        [K[q][majority(q)]] if majority(q) else ([K[q]["_rank1"]] if fallback == "rank1" else K[q]["_top3"])
    )]
    return {
        "fallback": fallback,
        "majority_available": selected, "no_majority": none,
        "missed_no_majority_with_best": missed, "majority_wrong_low": wrong, "majority_best_pick": best_pick,
        "new": new, "useful": useful, "useless": useless, "zeros": zeros,
        "coverage_138": {"ge_0.5": cov(0.5), "ge_0.75": cov(0.75), "eq_1.0": cov(1.0)},
        "coverage_exclude_refno": {"ge_0.5": cov(0.5, True), "ge_0.75": cov(0.75, True)},
        "coverage_refno_as_miss": {"ge_0.5": miss(0.5), "ge_0.75": miss(0.75)},
        "empty_138": {"count": sum(1 for q in qmax if qmax[q] is None),
                      "rate": round(sum(1 for q in qmax if qmax[q] is None) / 138, 4)},
        "entry_all": {
            "entries": len(all_scores),
            "available_rate_ge_0.5": round(sum(1 for s in all_scores if s >= 0.5) / len(all_scores), 4),
            "irrelevant_rate_eq_0": round(sum(1 for s in all_scores if s == 0) / len(all_scores), 4),
            "weighted_mean": round(statistics.mean(all_scores), 4),
        },
    }


out = {
    "note": "Majority vote across 5 lenient selector passes; fallback only when no choice got >=2 votes.",
    "choice_stability": dict(Counter(
        Counter([c for c in choices[q] if c in ("A", "B", "C", "D", "E")]).most_common(1)[0][1]
        for q in K if any(c in ("A", "B", "C", "D", "E") for c in choices[q])
    )),
    "majority_S2_rank1": evaluate("rank1"),
    "majority_S3_top3": evaluate("top3"),
}
DUMP(DEV / "p18_t_majority_vote.json", out)
print(json.dumps(out, ensure_ascii=False, indent=1))
