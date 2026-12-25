# -*- coding: utf-8 -*-
"""Compute the graded-metric result from the blind utility scores (option 1)."""
import json, statistics
from pathlib import Path

DEV = Path(r"E:\GPT Researcher\outputs\memory_eval_v4\dev")
key = {r["entry_id"]: r for r in json.loads((DEV / "p18_i_utility_key.json").read_text(encoding="utf-8"))}
r1 = {r["entry_id"]: r for r in json.loads((DEV / "handoff/utility_scores_rater1.json").read_text(encoding="utf-8"))["rows"]}
r2 = {r["entry_id"]: r for r in json.loads((DEV / "handoff/utility_scores_rater2.json").read_text(encoding="utf-8"))["rows"]}
fin = {r["entry_id"]: r for r in json.loads((DEV / "handoff/utility_scores_final.json").read_text(encoding="utf-8"))["rows"]}
part = [(e, fin[e]["final_score"]) for e, k in key.items() if k["group"] == "partial"]
comp = [fin[e]["final_score"] for e, k in key.items() if k["group"] == "complete"]
irr = [fin[e]["final_score"] for e, k in key.items() if k["group"] == "irrelevant"]
S = lambda s: (106 + s) / 116
sum_part = sum(v for _, v in part)
V1_valid = statistics.mean([v for v in comp if v > 0.25])
no_d069 = sum(v for e, v in part if key[e]["qid"] != "D069")
res = {
    "partial_scores": {key[e]["qid"] + "/" + key[e]["memory_id"]: v for e, v in part},
    "partial_mean": round(statistics.mean([v for _, v in part]), 4),
    "S_raw": round(S(sum_part), 4),
    "S_r1": round(S(sum(r1[e]["score"] for e, k in key.items() if k["group"] == "partial")), 4),
    "S_r2": round(S(sum(r2[e]["score"] for e, k in key.items() if k["group"] == "partial")), 4),
    "S_no_D069": round(S(no_d069), 4),
    "V1_complete_mean": round(statistics.mean(comp), 4),
    "V1_valid_mean": round(V1_valid, 4),
    "S_normalized": round(S(sum_part / V1_valid), 4),
    "S_no_D069_normalized": round(S(no_d069 / V1_valid), 4),
    "controls_complete": comp, "controls_irrelevant": irr,
    "w95": round((0.95 * 116 - 106) / 9, 4),
    "S_w": {str(w): round(S(9 * w), 4) for w in (0.3, 0.5, 0.7)},
    "empty_queries": 45, "relevant_queries": 138, "returned": 116, "fixed5": round(106 / 690, 4),
}
(DEV / "p18_j_graded_result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(res, ensure_ascii=False, indent=1))
