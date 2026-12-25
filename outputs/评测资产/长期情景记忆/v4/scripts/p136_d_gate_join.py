"""plan/69 §3.1 校准门对表：三路信号合并（尺子 i / 产品模型重放 / 双评估员盲判）。

输出 outputs/验收证据/plan69/gate_summary.json 与 stdout 汇总。
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
OUT = ROOT / "outputs" / "验收证据" / "plan69"

GMAP = [("p68a_on", "g0"), ("p68a_on_retry", "g1"), ("p68b_on", "g2"), ("p67b_r2", "g3")]


def group_of(unit_path: str) -> tuple[str, str]:
    for seg, g in GMAP:
        if f"/{seg}/" in unit_path or unit_path.endswith(f"/{seg}") or f"\\{seg}\\" in unit_path:
            return g, unit_path.replace("\\", "/").split("/")[-1]
    raise ValueError(unit_path)


def main() -> None:
    rep = json.loads((OUT / "replay_r1/replay_rows.json").read_text(encoding="utf-8"))
    ra = json.loads((OUT / "ratings_A.json").read_text(encoding="utf-8"))["ratings"]
    rb = json.loads((OUT / "ratings_B.json").read_text(encoding="utf-8"))["ratings"]

    # 键：(g, unit, facet_index) -> 各路信号
    model, truth = {}, {}
    for r in rep["results"]:
        g, name = r["unit"].split(":", 1)
        for row, t in zip(r["rows"], rep["truths"][r["unit"]]["facets"]):
            k = (g, name, row["facet_index"])
            model[k] = {"answered": row["answered"], "quote": row.get("quote", ""), "quote_ok": row.get("quote_ok", False)}
            truth[k] = t
    A = {(group_of(x["unit"])[0], group_of(x["unit"])[1], x["facet_index"]): x for x in ra}
    B = {(group_of(x["unit"])[0], group_of(x["unit"])[1], x["facet_index"]): x for x in rb}
    assert len(model) == len(truth) == len(A) == len(B) == 67, (len(model), len(A), len(B))

    rows = []
    for k in sorted(truth):
        a, b = A[k]["answered"], B[k]["answered"]
        blind = None if a != b else a
        rows.append({
            "key": list(k), "facet": truth[k]["text"], "truth_i": truth[k]["truth_i"],
            "matched_facts": [m["id"] for m in truth[k]["matched_facts"]],
            "model_answered": model[k]["answered"], "model_quote_ok": model[k]["quote_ok"],
            "blind_A": a, "blind_B": b, "blind_consensus": blind,
        })

    # 门线
    matched = [r for r in rows if r["truth_i"] != "unmatched"]
    missed = [r for r in rows if r["truth_i"] == "missed"]
    answered = [r for r in rows if r["truth_i"] == "answered"]
    gate_a = [r for r in missed if r["model_answered"]]
    gate_b = [r for r in answered if not r["model_answered"]]
    adjudicated = [r for r in gate_a if r["blind_consensus"] is True]  # 双评估员也判已答=尺子孤立
    disputes = [r for r in rows if r["blind_consensus"] is None]

    consensus = [r for r in rows if r["blind_consensus"] is not None]
    agree = [r for r in consensus if r["model_answered"] == r["blind_consensus"]]
    gate_c = len(agree) / len(consensus) if consensus else None

    durs = [r.get("seconds") or 0 for r in rep["results"]]
    quote_fail = [r for r in rows if r["model_answered"] and not r["model_quote_ok"]]
    model_unanswered = [r for r in rows if not r["model_answered"]]

    summary = {
        "units": len(rep["results"]), "facets": len(rows),
        "matched_facets": len(matched), "truth_answered": len(answered), "truth_missed": len(missed),
        "gate_a_漏判": len(gate_a), "gate_a_line": "<=1", "gate_a_pass": len(gate_a) <= 1,
        "gate_a_adjudication": {
            "双评估员同判已答(尺子孤立)": len(adjudicated),
            "逐例": [{"facet": r["facet"], "matched": r["matched_facts"]} for r in gate_a],
        },
        "gate_b_误判": len(gate_b), "gate_b_line": "<=1", "gate_b_pass": len(gate_b) <= 1,
        "gate_c_一致率": round(gate_c, 4), "gate_c_line": ">=0.85", "gate_c_pass": (gate_c or 0) >= 0.85,
        "consensus_facets": len(consensus), "blind_disputes": len(disputes),
        "dispute_list": [{"facet": r["facet"], "A": r["blind_A"], "B": r["blind_B"], "model": r["model_answered"]} for r in disputes],
        "seconds_max": max(durs), "over120": sum(1 for d in durs if d > 120), "gate_d_pass": sum(1 for d in durs if d > 120) <= 2,
        "model_unanswered_count": len(model_unanswered),
        "model_unanswered_list": [{"facet": r["facet"], "key": r["key"]} for r in model_unanswered],
        "quote_fail_count": len(quote_fail),
        "quote_fail_list": [{"facet": r["facet"], "key": r["key"]} for r in quote_fail],
    }
    (OUT / "gate_summary.json").write_text(json.dumps(
        {"summary": summary, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
