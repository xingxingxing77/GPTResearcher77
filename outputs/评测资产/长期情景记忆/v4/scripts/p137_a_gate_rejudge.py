"""plan/69 第 6 步：按 v3 真值五条＋用户裁决重判校准门四线（只用现有数据，无模型调用）。

输入：
- 模型判答：outputs/验收证据/plan69/replay_r1/replay_rows.json（prompt v1 第 1 轮）
- 双评估员：outputs/验收证据/plan69/ratings_{A,B}.json
- 钥匙尺（记法统一后）：五组 computed_*_n2/plan67_summary.json
- 方面↔事实绑定：outputs/验收证据/plan69/replay_r1/replay_rows.json 的 truths.matched_facts
- 用户裁决：outputs/验收证据/plan69/adjudications.json（v3 §3.2 之④⑤，覆盖其他路径）

输出：outputs/验收证据/plan69/gate_rejudge.json（可用 --out 改到别处，原文件不动）

真值规则与判分器 p134_a.facet_truth 是同一套（plan/69 §3.2 真值五条），
2026-12-05 用户裁定规则①补一个条件："且两位评估员不都判没答"——
事实命中但两位评估员一致判没答的方面算争议，不算确实已答。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
OUT = ROOT / "outputs" / "验收证据" / "plan69"

N2 = {
    "g0": ROOT / "outputs/评测资产/工作记忆/形状卷/v2/work/computed_p68a_on_n2/plan67_summary.json",
    "g1": ROOT / "outputs/评测资产/工作记忆/形状卷/v2/work/computed_p68a_on_retry_n2/plan67_summary.json",
    "g2": ROOT / "outputs/评测资产/工作记忆/领域卷/work/computed_p68b_on_n2/plan67_summary.json",
    "g3": ROOT / "outputs/评测资产/工作记忆/领域卷/work/computed_p67b_r2_n2/plan67_summary.json",
}
PACK_PATHS = {
    "p68a_on": "g0", "p68a_on_retry": "g1", "p68b_on": "g2", "p67b_r2": "g3",
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None, help="输出 json 路径；默认 outputs/验收证据/plan69/gate_rejudge.json")
    args = ap.parse_args()
    rep = json.loads((OUT / "replay_r1/replay_rows.json").read_text(encoding="utf-8"))
    adj = json.loads((OUT / "adjudications.json").read_text(encoding="utf-8"))["items"]
    adj_map = {(PACK_PATHS[a["group"]], a["unit"], a["facet_index"]): a["verdict"] for a in adj}

    # 钥匙尺（记法统一后）事实命中：{g: {unit: {fact_id: s4}}}
    post = {}
    for g, p in N2.items():
        s = json.loads(p.read_text(encoding="utf-8"))
        post[g] = {u: {f["id"]: f["s4"] for f in v["facts"]} for u, v in s["units"].items()}

    def group_of(unit_path: str) -> tuple[str, str]:
        for seg, g in PACK_PATHS.items():
            if f"/{seg}/" in unit_path.replace("\\", "/"):
                return g, unit_path.replace("\\", "/").split("/")[-1]
        raise ValueError(unit_path)

    A, B = {}, {}
    for tag, store in (("A", A), ("B", B)):
        data = json.loads((OUT / f"ratings_{tag}.json").read_text(encoding="utf-8"))["ratings"]
        for r in data:
            g, name = group_of(r["unit"])
            store[(g, name, r["facet_index"])] = r["answered"]

    model = {}
    truths = rep["truths"]
    rows_out = []
    for r in rep["results"]:
        g, name = r["unit"].split(":", 1)
        for row, t in zip(r["rows"], truths[r["unit"]]["facets"]):
            k = (g, name, row["facet_index"])
            model[k] = row["answered"]
            matched_ids = [m["id"] for m in t["matched_facts"]]
            if k in adj_map:  # 规则⑤：裁决覆盖
                truth, how = adj_map[k], "用户裁决"
            elif matched_ids:
                vals = [post[g][name].get(fid) for fid in matched_ids]
                if all(vals):
                    a, b = A.get(k), B.get(k)
                    if a is False and b is False:
                        # 规则①补充条件：两位评估员都判没答 → 争议，进裁决
                        truth, how = None, "规则①争议（事实命中但评估员一致判没答）"
                    else:
                        truth, how = "answered", "规则①钥匙尺确认已答（记法统一后）＋评估员不都判没答"
                elif not any(vals):
                    a, b = A.get(k), B.get(k)
                    if a is False and b is False:
                        truth, how = "missed", "规则③钥匙尺没答＋两评估员一致判没答"
                    else:
                        truth, how = None, "规则③争议（未在裁决包内＝流程缺口）"
                else:
                    truth, how = None, "混合（本轮数据未出现）"
            else:
                a, b = A.get(k), B.get(k)
                if a == b:
                    truth, how = ("answered" if a else "missed"), "规则②无事实绑定，两评估员一致"
                else:
                    truth, how = None, "规则②争议（未在裁决包内＝流程缺口）"
            rows_out.append({
                "key": list(k), "facet": t["text"], "truth_i_round1": t["truth_i"],
                "model_answered": row["answered"], "blind_A": A.get(k), "blind_B": B.get(k),
                "truth_v3": truth, "how": how,
            })

    unresolved = [x for x in rows_out if x["truth_v3"] is None]
    answered = [x for x in rows_out if x["truth_v3"] == "answered"]
    missed = [x for x in rows_out if x["truth_v3"] == "missed"]
    gate_a = [x for x in missed if x["model_answered"]]
    gate_b = [x for x in answered if not x["model_answered"]]

    consensus = [x for x in rows_out if x["blind_A"] == x["blind_B"]]
    agree = [x for x in consensus if x["model_answered"] == x["blind_A"]]
    gate_c = len(agree) / len(consensus) if consensus else None

    durs = [r.get("seconds") or 0 for r in rep["results"]]
    summary = {
        "basis": "plan/69 v3 §3.2 真值五条 + 用户裁决 2026-12-05（adjudications.json）；规则①含补充条件（两位评估员不都判没答）；模型判答取 prompt v1 第 1 轮，未新增模型调用",
        "facets": len(rows_out),
        "truth_answered": len(answered), "truth_missed": len(missed),
        "truth_unresolved": len(unresolved),
        "unresolved_list": [{"facet": x["facet"], "how": x["how"]} for x in unresolved],
        "gate_a": {"value": len(gate_a), "line": "<=1", "pass": len(gate_a) <= 1,
                   "list": [{"facet": x["facet"], "key": x["key"]} for x in gate_a]},
        "gate_b": {"value": len(gate_b), "line": "<=1", "pass": len(gate_b) <= 1,
                   "list": [{"facet": x["facet"], "key": x["key"]} for x in gate_b]},
        "gate_c": {"value": round(gate_c, 4) if gate_c is not None else None,
                   "line": ">=0.85", "pass": (gate_c or 0) >= 0.85, "consensus_facets": len(consensus)},
        "gate_d": {"over180": sum(1 for d in durs if d > 180), "seconds_max": max(durs),
                   "line": "超 180 秒 >2 才调上限", "pass": sum(1 for d in durs if d > 180) <= 2},
        "adjudicated": len(adj_map),
        "truth_missed_list": [{"facet": x["facet"], "key": x["key"], "how": x["how"]} for x in missed],
    }
    out_path = Path(args.out) if args.out else OUT / "gate_rejudge.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(
        {"summary": summary, "rows": rows_out}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(
        {k: v for k, v in summary.items() if k != "truth_missed_list"}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
