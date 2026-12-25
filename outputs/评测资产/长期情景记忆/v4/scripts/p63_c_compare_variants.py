# -*- coding: utf-8 -*-
"""判定层三变体对比：基线 3.5 / 门槛 2.8 / 门槛 3.5+跨主题组合前提核验。

只比判定层输出（池/放行/证据覆盖），不重跑答案与评分；不作能力结论。
输出：frozen/work/judge_variants_comparison.json
"""
import io
import json
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
v = {q["id"]: q for q in json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]}
VARIANTS = {
    "base_3.5": W / "frozen_v8_judge_result.json",
    "t28": W / "frozen_v8_judge_result_t28.json",
    "relation_3.5": W / "frozen_v8_judge_result_rel.json",
}


def load(p):
    return {r["qid"]: r for r in json.loads(p.read_text(encoding="utf-8"))["rows"]}


def metrics(rows):
    out = {}
    for lab in ("direct_single", "direct_double", "partial", "irrelevant"):
        qids = [qid for qid, q in v.items() if q["label"] == lab]
        out[lab] = {
            "n": len(qids),
            "empty": sum(1 for qid in qids if rows[qid]["empty"]),
            "evidence_hit": sum(1 for qid in qids if set(rows[qid]["returned"]) & set(v[qid].get("evidence") or [])),
            "both_evidence": (sum(1 for qid in qids if set(v[qid].get("evidence") or []) <= set(rows[qid]["returned"]))
                              if lab == "direct_double" else None),
            "avg_pool": round(sum(len(rows[qid]["pool"]) for qid in qids) / len(qids), 2),
        }
    out["L2_qids"] = {qid: (not rows[qid]["empty"]) for qid, q in v.items()
                      if q["label"] == "irrelevant" and q.get("layer") == "L2"}
    return out


res = {"note": "判定层三变体对比：base=产品门槛 3.5；t28=门槛 2.8；relation=3.5+跨主题组合前提核验。只比判定层。"}
for name, p in VARIANTS.items():
    if p.exists():
        res[name] = metrics(load(p))
    else:
        res[name] = None
(W / "judge_variants_comparison.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
for name in VARIANTS:
    print(name, json.dumps(res[name], ensure_ascii=False))
