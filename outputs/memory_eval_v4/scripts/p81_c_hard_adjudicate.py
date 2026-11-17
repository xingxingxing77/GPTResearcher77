# -*- coding: utf-8 -*-
import hashlib, io, json, sys
from pathlib import Path
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
W=Path("E:/GPT Researcher/outputs/memory_eval_v4/frozen/work"); H=Path("E:/GPT Researcher/outputs/memory_eval_v4/dev/handoff")
SHA=lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()
entries={}
for p in (1,2):
    for e in json.loads((H/f"hard_product_pkg_part{p}.json").read_text(encoding="utf-8"))["entries"]: entries[e["entry_id"]]=e
r1={}
for p in (1,2):
    for r in json.loads((H/f"hard_product_scores_rater1_part{p}.json").read_text(encoding="utf-8")): r1[r["entry_id"]]=r
k=json.loads((W/"hard_product_rater2_key.json").read_text(encoding="utf-8")); mp={m["review_id"]:m["entry_id"] for m in k["mapping"]}
r2={mp[r["review_id"]]:r for r in json.loads((H/"hard_product_scores_rater2.json").read_text(encoding="utf-8"))}
dis=[e for e,r in r2.items() if abs(float(r1[e]["score"])-float(r["score"]))>=0.25]
print("disputes",len(dis),dis)
rows=[]; order=sorted(dis,key=lambda x:SHA("hp_adj|"+x))
for i,e in enumerate(order,1):
    x=entries[e]; rows.append({"case_id":f"Q{i:02d}","query":x["query"],"answer":x["answer"],"reference_answer":x["reference_answer"],
        "rater1":{"score":r1[e]["score"],"reason":r1[e].get("reason","")},"rater2":{"score":r2[e]["score"],"reason":r2[e].get("reason","")}})
(H/"hard_product_adjudication_input.json").write_text(json.dumps({"note":"难题集产品链分歧裁定包","rubric":json.loads((W/"v8_joint2_key.json").read_text(encoding="utf-8"))["rubric"],"entries":rows},ensure_ascii=False,indent=1),encoding="utf-8")
(W/"hard_product_adjudication_key.json").write_text(json.dumps({"mapping":[{"case_id":r["case_id"],"entry_id":e} for r,e in zip(rows,order)]},ensure_ascii=False,indent=1),encoding="utf-8")
