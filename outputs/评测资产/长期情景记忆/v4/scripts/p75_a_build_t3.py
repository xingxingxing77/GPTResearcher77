# -*- coding: utf-8 -*-
"""处理臂 v3 = v2 + Z093 并集补证据（只改 Z093）。输出 t3 交付与答案。"""
import io
import json
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
W = Path(r"E:\GPT Researcher\outputs\memory_eval_v4\frozen\work")
v = {q["id"]: q for q in json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]}
t2d = json.loads((W / "frozen_v8_t2_s3_deliver.json").read_text(encoding="utf-8"))["rows"]
t2a = json.loads((W / "frozen_v8_t2_answers.json").read_text(encoding="utf-8"))
union = json.loads((W / "v8_pool_union_selector_doubles.json").read_text(encoding="utf-8"))
z = json.loads((W / "v8_z093_union_answer.json").read_text(encoding="utf-8"))
scores = json.loads((W / "frozen_v8_rerank_scores_k20_10.json").read_text(encoding="utf-8"))

deliver = {qid: row for qid, row in t2d.items()}
answers = {qid: a for qid, a in t2a.items()}
qid = "Z093"
sel = union[qid]["selected"]
sm = scores[qid]["scores"]
ordered = sorted(sel, key=lambda m: (-sm.get(m, 0), m))
rank = {m: i + 1 for i, m in enumerate(sorted(sm, key=lambda x: (-sm[x], x)))}
deliver[qid] = {"label": "direct_double", "mode": "multifact_union",
                "delivered": [{"memory_id": m, "rerank_rank": rank.get(m)} for m in ordered]}
answers[qid] = {**answers[qid], "delivered": ordered, "answer": z["answer"], "error": ""}
(W / "frozen_v8_t3_s3_deliver.json").write_text(json.dumps({"note": "处理臂 v3：v2 + Z093 并集补证据",
                                                            "rows": deliver}, ensure_ascii=False, indent=1),
                                                 encoding="utf-8")
(W / "frozen_v8_t3_answers.json").write_text(json.dumps(answers, ensure_ascii=False, indent=1), encoding="utf-8")

rel = [q for q in v if v[q]["label"] != "irrelevant"]
rd = {q: {x["memory_id"] for x in deliver[q]["delivered"]} for q in rel}
hit = sum(1 for q in rel if rd[q] & set(v[q].get("evidence") or []))
both = sum(1 for q in rel if v[q]["label"] == "direct_double" and set(v[q]["evidence"]) <= rd[q])
print("answers", len(answers), "err", sum(1 for a in answers.values() if not a.get("answer")))
print("evidence hit", hit, "/", len(rel), "double both", both, "/80")
