# -*- coding: utf-8 -*-
"""处理臂 v2：把多事实交付选择器接进交付层，生成 t2 交付与答案。

- 双记忆：用 v8_multifact_selector_doubles.json 的 selected（最多 3 条，按重排分排序）；
- 单记忆/部分：沿用处理臂 v1 交付；
- 答案：改动题用 v8_multifact_changed_answers.json 的新答案，其余沿用 v1。
输出：frozen_v8_t2_s3_deliver.json、frozen_v8_t2_answers.json
"""
import io
import json
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
W = Path(r"E:\GPT Researcher\outputs\memory_eval_v4\frozen\work")

v = {q["id"]: q for q in json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]}
old_deliver = json.loads((W / "frozen_v8_t_s3_deliver.json").read_text(encoding="utf-8"))["rows"]
old_answers = json.loads((W / "frozen_v8_t_answers.json").read_text(encoding="utf-8"))
selector = json.loads((W / "v8_multifact_selector_doubles.json").read_text(encoding="utf-8"))
changed = {c["qid"]: c for c in json.loads((W / "v8_multifact_changed_answers.json").read_text(encoding="utf-8"))}
scores = json.loads((W / "frozen_v8_rerank_scores_k20_10.json").read_text(encoding="utf-8"))

deliver = {}
for qid, q in v.items():
    old = old_deliver.get(qid)
    if q["label"] != "direct_double":
        deliver[qid] = old
        continue
    sel = (selector.get(qid) or {}).get("selected") or [x["memory_id"] for x in old.get("delivered", [])]
    sm = scores.get(qid, {}).get("scores", {})
    ordered = sorted(sel, key=lambda m: (-sm.get(m, 0), m))[:3]
    rank = {m: i + 1 for i, m in enumerate(sorted(sm, key=lambda x: (-sm[x], x)))}
    deliver[qid] = {"label": q["label"], "mode": "multifact_selector",
                    "delivered": [{"memory_id": m, "rerank_rank": rank.get(m)} for m in ordered]}
(W / "frozen_v8_t2_s3_deliver.json").write_text(json.dumps({
    "note": "处理臂 v2 交付：双记忆用多事实交付选择器，单/部分沿用 v1。",
    "rows": deliver,
}, ensure_ascii=False, indent=1), encoding="utf-8")

answers = {}
for qid, a in old_answers.items():
    if qid in changed:
        answers[qid] = {**a, "delivered": changed[qid]["new"],
                        "answer": changed[qid]["new_answer"], "error": ""}
    else:
        answers[qid] = a
(W / "frozen_v8_t2_answers.json").write_text(json.dumps(answers, ensure_ascii=False, indent=1), encoding="utf-8")

rel = [q for q in v if v[q]["label"] != "irrelevant"]
rd = {qid: {x["memory_id"] for x in deliver[qid]["delivered"]} for qid in rel}
hit = sum(1 for qid in rel if rd[qid] & set(v[qid].get("evidence") or []))
both = sum(1 for qid in rel if v[qid]["label"] == "direct_double" and set(v[qid]["evidence"]) <= rd[qid])
empty = [qid for qid in rel if not deliver[qid]["delivered"]]
print("answers", len(answers), "err", sum(1 for a in answers.values() if not a.get("answer")))
print("evidence hit", hit, "/", len(rel), "double both", both, "/80", "empty relevant", len(empty))
print("changed qids", sorted(changed))
