# -*- coding: utf-8 -*-
"""对比 v8 判定层在门槛 3.5（基线）与 2.8（诊断实验）下的池/放行/证据覆盖。

只比判定层输出，不重跑答案与评分；用途是看门槛下调的收益与误召回风险，不作能力结论。
输出：frozen/work/judge_threshold_comparison.json
"""
import io
import json
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
SET = WORK / "frozen_set_v8.json"
BASE = WORK / "frozen_v8_judge_result.json"
T28 = WORK / "frozen_v8_judge_result_t28.json"

v = {q["id"]: q for q in json.loads(SET.read_text(encoding="utf-8"))["queries"]}


def load(path):
    return {r["qid"]: r for r in json.loads(path.read_text(encoding="utf-8"))["rows"]}


base, t28 = load(BASE), load(T28)


def metrics(rows, name):
    out = {"name": name}
    for lab in ("direct_single", "direct_double", "partial", "irrelevant"):
        qids = [qid for qid, q in v.items() if q["label"] == lab]
        empty = sum(1 for qid in qids if rows[qid]["empty"])
        ev_hit = sum(1 for qid in qids if set(rows[qid]["returned"]) & set(v[qid].get("evidence") or []))
        both = None
        if lab == "direct_double":
            both = sum(1 for qid in qids if set(v[qid].get("evidence") or []) <= set(rows[qid]["returned"]))
        out[lab] = {"n": len(qids), "empty": empty, "evidence_hit": ev_hit,
                    "both_evidence": both,
                    "avg_pool": round(sum(len(rows[qid]["pool"]) for qid in qids) / len(qids), 2)}
    return out


res = {"note": "判定层门槛对比：3.5=产品配置；2.8=诊断实验。只比判定层，不含答案评分。",
       "baseline": metrics(base, "threshold 3.5"),
       "t28": metrics(t28, "threshold 2.8")}
(WORK / "judge_threshold_comparison.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
for k in ("baseline", "t28"):
    print(k, json.dumps(res[k], ensure_ascii=False))
