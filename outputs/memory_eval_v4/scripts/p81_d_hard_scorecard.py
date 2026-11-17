# -*- coding: utf-8 -*-
import io, json, statistics, sys
from collections import Counter, defaultdict
from pathlib import Path
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
W=Path("E:/GPT Researcher/outputs/memory_eval_v4/frozen/work"); H=Path("E:/GPT Researcher/outputs/memory_eval_v4/dev/handoff")
v={q["id"]:q for q in json.loads(Path("E:/GPT Researcher/outputs/memory_eval_v4/hard_questions/难题目-2026-11-16.json").read_text(encoding="utf-8"))["queries"]}
ans=json.loads((W/"hard_product_answers.json").read_text(encoding="utf-8"))
key={k["entry_id"]:k for k in json.loads((W/"hard_product_key.json").read_text(encoding="utf-8"))["key"]}
r1={}
for p in (1,2):
    for r in json.loads((H/f"hard_product_scores_rater1_part{p}.json").read_text(encoding="utf-8")): r1[r["entry_id"]]=r
adjk={m["case_id"]:m["entry_id"] for m in json.loads((W/"hard_product_adjudication_key.json").read_text(encoding="utf-8"))["mapping"]}
adj={adjk[r["case_id"]]:r for r in json.loads((H/"hard_product_adjudication_result.json").read_text(encoding="utf-8"))}
final={e:(adj[e]["final_score"] if e in adj else r1[e]["score"]) for e in r1}
scores=defaultdict(list)
for e,k in key.items(): scores[k["label"]].append(final[e])
def stats(vals):
    return {"n":len(vals),"mean":round(statistics.mean(vals),4),"ge0.5":sum(1 for x in vals if x>=0.5),"ge0.75":sum(1 for x in vals if x>=0.75),"eq1":sum(1 for x in vals if x>=1.0)} if vals else {"n":0}
print("blocks",{k:stats(v) for k,v in scores.items()})
rel=[q for q in v if v[q]["label"]!="irrelevant"]
irr=[q for q in v if v[q]["label"]=="irrelevant"]
hit=sum(1 for q in rel if set(x[:8] for x in ans[q]["delivered"]) & set(v[q]["evidence"]))
both=sum(1 for q in rel if v[q]["label"]=="direct_double" and set(v[q]["evidence"])<=set(x[:8] for x in ans[q]["delivered"]))
empty=[q for q in rel if not ans[q]["delivered"]]
false=[q for q in irr if ans[q]["delivered"]]
print("evidence hit",hit,"/",len(rel),"double both",both,"/10","empty rel",len(empty),empty,"irr false",len(false),"/4",false)
print("dist",Counter(str(x) for e in r1 for x in [final[e]]))
