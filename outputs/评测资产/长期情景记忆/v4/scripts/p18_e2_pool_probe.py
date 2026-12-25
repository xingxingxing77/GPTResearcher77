# -*- coding: utf-8 -*-
"""E2 前置盘点：50 条子集在候选门槛档下的判定池规模（本地计算，无 LLM 调用）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO_ROOT))

from gpt_researcher.memory.episodic_memory import _extract_years  # noqa: E402

DEV_DIR = Path(__file__).resolve().parent.parent / "dev"

dev = json.loads((DEV_DIR / "dev_set_draft.json").read_text(encoding="utf-8"))
cards = json.loads((DEV_DIR / "e1_rewrite_cards.json").read_text(encoding="utf-8"))
scores = json.loads((DEV_DIR / "rerank_scores_k20_10.json").read_text(encoding="utf-8"))
full = json.loads((DEV_DIR / "memory_full_text.json").read_text(encoding="utf-8"))
summary = {m["memory_id"]: m["summary"] for m in full}

subset_ids = list(cards.keys())
dev_by_id = {q["id"]: q for q in dev["queries"]}
print(f"subset={len(subset_ids)} dev={len(dev['queries'])}")

THRESHOLDS = [7.3436, 5.5, 4.5]
CAP = 8

for t in THRESHOLDS:
    total_calls = 0
    pool_sizes = []
    per_label = {}
    for qid in subset_ids:
        q = dev_by_id[qid]
        sm = scores[qid].get("scores", {})
        ordered = sorted(sm.items(), key=lambda kv: (-kv[1], kv[0]))
        passing = [m for m, s in ordered if s >= t]
        q_years = _extract_years(q["q"])
        if q_years:
            kept = []
            for m in passing:
                m_years = _extract_years(q["q"] + " " + summary[m])
                if m_years and q_years.isdisjoint(m_years):
                    continue
                kept.append(m)
            passing = kept
        pool = passing[:CAP]
        pool_sizes.append(len(pool))
        total_calls += len(pool)
        lbl = q["label"] + (":" + (q.get("layer") or "") if q.get("layer") else "")
        per_label.setdefault(lbl, []).append(len(pool))
    uniq = set()
    for qid in subset_ids:
        # 跨门槛唯一候选（签名缓存口径）
        q = dev_by_id[qid]
        sm = scores[qid].get("scores", {})
        ordered = sorted(sm.items(), key=lambda kv: (-kv[1], kv[0]))
        passing = [m for m, s in ordered if s >= 4.5]  # 最低档包含其余档
        q_years = _extract_years(q["q"])
        if q_years:
            kept = []
            for m in passing:
                m_years = _extract_years(q["q"] + " " + summary[m])
                if m_years and q_years.isdisjoint(m_years):
                    continue
                kept.append(m)
            passing = kept
        for m in passing[:CAP]:
            uniq.add((qid, m))
    print(f"threshold={t}: pool_calls={total_calls} avg={total_calls/len(subset_ids):.1f} "
          f"empty={sum(1 for x in pool_sizes if x==0)} max={max(pool_sizes)}")
    print(f"  by_label={ {k: (sum(v), len(v)) for k, v in sorted(per_label.items())} }")
    print(f"  unique(qid,mem) across all tiers<=4.5: {len(uniq)}")
