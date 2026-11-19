# -*- coding: utf-8 -*-
"""plan/30+31 记分卡：只汇总实验读数，不评分。"""
import io
import json
import math
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
ROOT = Path(r"E:\GPT Researcher")
W = ROOT / "outputs/memory_eval_v4/frozen/work"
block = json.loads((W / "partial_fallback_block.json").read_text(encoding="utf-8"))
evald = json.loads((W / "partial_fallback_eval.json").read_text(encoding="utf-8"))["results"]
control, treatment = evald["control"], evald["treatment"]

POS = [x["id"] for x in block["positive"]]
TARGET = ["H26", "20", "21", "28"]
NEG = [x["id"] for x in block["negative"]]
L2 = [x["id"] for x in block["l2"]]
UNREL = [x["id"] for x in block["unrelated"]]
DIRECT = [x["id"] for x in block["direct"]]


def nonempty(rows, ids):
    return [i for i in ids if rows.get(i) and not rows[i]["empty"]]


def pct(values, q):
    values = sorted(values)
    if not values:
        return None
    idx = min(len(values) - 1, max(0, int(round(q * (len(values) - 1)))))
    return values[idx]


def wilson(k, n, z=1.96):
    if n == 0:
        return None, None
    p = k / n
    denom = 1 + z * z / n
    c = p + z * z / (2 * n)
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (c - m) / denom), min(1.0, (c + m) / denom)


def summarize(rows, ids):
    ne = nonempty(rows, ids)
    lo, hi = wilson(len(ne), len(ids))
    return {"n": len(ids), "nonempty": len(ne), "ids": ne,
            "rate": round(len(ne) / len(ids), 4) if ids else None,
            "ci95": [None if lo is None else round(lo, 4), None if hi is None else round(hi, 4)]}


out = {
    "positive": {"control": summarize(control, POS), "treatment": summarize(treatment, POS)},
    "target4": {"control": summarize(control, TARGET), "treatment": summarize(treatment, TARGET)},
    "negative6": {"control": summarize(control, NEG), "treatment": summarize(treatment, NEG)},
    "l2_4": {"treatment": summarize(treatment, L2)},
    "unrelated_80": {"treatment": summarize(treatment, UNREL)},
    "direct_5": {"treatment": summarize(treatment, DIRECT)},
    "fallback": [
        {"id": r["id"], "mode": r["fallback"].get("mode"), "chosen": r["fallback"].get("chosen"),
         "delivered": r["fallback"].get("delivered"), "votes": r["fallback"].get("votes")}
        for r in treatment.values() if r.get("fallback")
    ],
    "judge_fail_closed": [
        {"id": r["id"], "q": r["q"]} for r in treatment.values() if r.get("judge_fail_closed")
    ],
}

lat_c = [r["latency_ms"] for r in control.values() if r.get("latency_ms") is not None]
lat_t = [r["latency_ms"] for r in treatment.values() if r.get("latency_ms") is not None]
fallback_lats = [
    r["fallback"].get("latency_ms")
    for r in treatment.values()
    if r.get("fallback") and r["fallback"].get("latency_ms") is not None
]
out["latency"] = {
    "control": {"n": len(lat_c), "p50": pct(lat_c, 0.5), "p95": pct(lat_c, 0.95), "max": max(lat_c) if lat_c else None},
    "treatment": {"n": len(lat_t), "p50": pct(lat_t, 0.5), "p95": pct(lat_t, 0.95), "max": max(lat_t) if lat_t else None},
}
out["fallback_latency_ms"] = {
    "n": len(fallback_lats), "p50": pct(fallback_lats, 0.5),
    "p95": pct(fallback_lats, 0.95), "max": max(fallback_lats) if fallback_lats else None,
}

# 判据（答案质量项留给评分代理）
ctl_neg = set(out["negative6"]["control"]["ids"])
trt_neg = set(out["negative6"]["treatment"]["ids"])
gates = {
    "target_nonempty_ge2": len(out["target4"]["treatment"]["ids"]) >= 2,
    "h26_nonempty": "H26" in out["target4"]["treatment"]["ids"],
    "positive_nonempty_ge9": len(out["positive"]["treatment"]["ids"]) >= 9,
    "negative_no_new": trt_neg == ctl_neg,
    "l2_zero": len(out["l2_4"]["treatment"]["ids"]) == 0,
    "unrelated_zero": len(out["unrelated_80"]["treatment"]["ids"]) == 0,
    "direct_5": len(out["direct_5"]["treatment"]["ids"]) == 5,
    "fallback_latency_p95_le_10s": (out["fallback_latency_ms"]["p95"] or 0) <= 10000,
}
out["gates"] = gates
out["gates_passed_except_answer_quality"] = all(gates.values())
(W / "partial_fallback_scorecard.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(out, ensure_ascii=False, indent=1))
