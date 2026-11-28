# -*- coding: utf-8 -*-
"""全量重评·子代理盲评包构建（用户 2026-11-28 裁定：评估员不用云端大模型）。

把新旧两包答案（新=rescore_full 300 题、旧=report83_baseline 300 题）混洗、
匿名编号 E001-E600、切 10 批各 60 题，落盘到 rescore_subagent_eval/chunk_*.json。
子代理只见 query+answer（不给 qid/来源/分块），评分口径沿用同一份 score_prompt.md。
"""
import json
import random
from pathlib import Path

W = Path(r"E:\GPT Researcher\outputs\memory_eval_v4\frozen\work")
OUT = W / "rescore_subagent_eval"
OUT.mkdir(exist_ok=True)

new = json.loads((W / "rescore_full/answers.json").read_text(encoding="utf-8"))
old = json.loads((W / "rescore_full_report83_baseline/answers.json").read_text(encoding="utf-8"))

items = []
for qid, a in new.items():
    items.append({"pkg": "new", "qid": qid, "query": a["query"], "answer": a["answer"]})
for qid, a in old.items():
    items.append({"pkg": "old", "qid": qid, "query": a["query"], "answer": a["answer"]})
assert len(items) == 600, len(items)

rng = random.Random(20261128)
rng.shuffle(items)
chunks = [items[i * 60:(i + 1) * 60] for i in range(10)]
mapping = {}
for ci, chunk in enumerate(chunks, 1):
    rows = []
    for k, it in enumerate(chunk, 1):
        eid = f"E{(ci - 1) * 60 + k:03d}"
        mapping[eid] = {"pkg": it["pkg"], "qid": it["qid"]}
        rows.append({"eid": eid, "query": it["query"], "answer": it["answer"]})
    (OUT / f"chunk_{ci:02d}.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
(OUT / "blind_map.json").write_text(
    json.dumps(mapping, ensure_ascii=False, indent=1), encoding="utf-8")
n_old = sum(1 for v in mapping.values() if v["pkg"] == "old")
print(f"盲评包就绪：600 条（旧 {n_old} / 新 {600 - n_old}），10 批各 60，匿名 E001-E600")
