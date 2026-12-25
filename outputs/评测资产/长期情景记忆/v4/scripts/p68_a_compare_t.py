# -*- coding: utf-8 -*-
"""控制臂（v8 官方）vs 处理臂（T1+meta）对比，含核心缺失 capped 敏感性。

输出：frozen/work/v8_t_vs_official_comparison.json
"""
import io
import json
import statistics
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
W = Path(r"E:\GPT Researcher\outputs\memory_eval_v4\frozen\work")


def load(name):
    return json.loads((W / name).read_text(encoding="utf-8"))


ctrl = load("frozen_v8_scorecard.json")
t = load("frozen_v8_t_scorecard.json")
core = set(load("frozen_v8_core_missing.json")["core"])
group = load("frozen_w8_partial_grouping.json")

t_rows = load("frozen_v8_t_final_scores.json")["rows"]
gap = [r for r in t_rows if r["qid"] in set(group["data_gap"])]
gap_capped = [min(r["final_score"], 0.5) if r["qid"] in core else r["final_score"] for r in gap]


def stats(scores):
    n = len(scores)
    if not n:
        return {"n": 0}
    return {"n": n, "mean": round(statistics.mean(scores), 4),
            "ge_0.5": sum(1 for s in scores if s >= 0.5),
            "ge_0.75": sum(1 for s in scores if s >= 0.75),
            "eq_1.0": sum(1 for s in scores if s >= 1.0)}


def block(card, name):
    b = card["blocks"].get(name, {})
    return {k: b.get(k) for k in ("n", "mean", "ge_0.5", "ge_0.75", "eq_1.0")}


out = {
    "note": "控制臂=v8 官方（门槛3.5/池8/默认判定）；处理臂=T1（2.8/池12/双事实互补）+库级组合前提核验。",
    "blocks": {},
    "guardrails": {"control": {"irrelevant_recall": ctrl.get("irrelevant_recall"),
                               "empty_relevant": ctrl.get("empty_relevant"),
                               "delivered_evidence_hit": ctrl.get("delivered_evidence_hit")},
                   "treatment": {"irrelevant_recall": t.get("irrelevant_recall"),
                                 "empty_relevant": t.get("empty_relevant"),
                                 "delivered_evidence_hit": t.get("delivered_evidence_hit")}},
    "partial_gap_capped_treatment": stats(gap_capped),
    "partial_gap_official_treatment": stats([r["final_score"] for r in gap]),
    "gates_control": ctrl.get("gates"),
    "gates_treatment": t.get("gates"),
}
for name in ("单记忆直接", "双记忆直接", "部分-可回答", "部分-数据缺口"):
    out["blocks"][name] = {"control": block(ctrl, name), "treatment": block(t, name)}
(W / "v8_t_vs_official_comparison.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
for name, v in out["blocks"].items():
    print(name, "control", v["control"], "treatment", v["treatment"])
print("guardrails", json.dumps(out["guardrails"], ensure_ascii=False))
print("partial gap capped treatment", out["partial_gap_capped_treatment"])
