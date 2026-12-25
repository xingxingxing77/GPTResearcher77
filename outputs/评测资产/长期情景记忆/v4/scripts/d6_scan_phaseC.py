# -*- coding: utf-8 -*-
"""D6-5 阶段 C：选定配置的重排复核（4 臂 × 200 = 800 次请求，恰好预算上限）。

臂位（§11.3 最多 3 混合 + 1 稠密基线）：
  k20_10 : RRF k=20, 两路各 10（生产默认候选）
  k60_10 : RRF k=60, 两路各 10
  k10_5  : RRF k=10, 两路各 5
  dense  : 稠密基线（稠密排名前 10，无关键词路）
分数落盘 dev/rerank_scores_<arm>.json；门槛扫描在阶段 D 离线进行。
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO_ROOT))

from gpt_researcher.memory.rank_fusion import rrf_fuse  # noqa: E402

DEV_DIR = Path(__file__).resolve().parent.parent / "dev"
RERANK_URL = "http://127.0.0.1:8081/rerank"
ARMS = [
    ("k20_10", 20, 10),
    ("k60_10", 60, 10),
    ("k10_5", 10, 5),
    ("dense", None, 10),
]
MAX_CANDIDATES = 20


def main() -> None:
    dev = json.loads((DEV_DIR / "dev_set_draft.json").read_text(encoding="utf-8"))
    cache = json.loads((DEV_DIR / "scan_cache.json").read_text(encoding="utf-8"))
    summary8 = {
        m["memory_id"]: m["summary"]
        for m in json.loads((DEV_DIR / "memory_full_text.json").read_text(encoding="utf-8"))
    }

    for arm, k, per_path in ARMS:
        out = DEV_DIR / f"rerank_scores_{arm}.json"
        if out.exists():
            print(f"[C] {arm}: cached, skip", flush=True)
            continue
        started = time.perf_counter()
        results = {}
        for index, q in enumerate(dev["queries"], 1):
            entry = cache["queries"][q["id"]]
            if arm == "dense":
                ranked = [m[:8] for m in entry["dense_ranked"][:per_path]]
            else:
                dense = [m[:8] for m in entry["dense_ranked"][:per_path]]
                keyword = [m[:8] for m in entry["keyword_ranked"][:per_path]]
                ranked = [
                    c.memory_id for c in rrf_fuse(dense, keyword, k=k)
                ][:MAX_CANDIDATES]
            pairs = [{"id": mid, "text": q["q"] + " " + summary8[mid]} for mid in ranked]
            if not pairs:
                results[q["id"]] = {"scores": {}}
                continue
            response = httpx.post(
                RERANK_URL,
                json={"query": q["q"], "candidates": pairs},
                timeout=30.0,
            )
            if response.status_code != 200:
                results[q["id"]] = {
                    "error": f"http {response.status_code}: {response.text[:120]}"
                }
                continue
            data = response.json()
            results[q["id"]] = {
                "scores": {row["id"]: row["score"] for row in data["scores"]}
            }
            if index % 25 == 0:
                print(
                    f"[C] {arm}: {index}/200 elapsed={time.perf_counter()-started:.0f}s",
                    flush=True,
                )
        out.write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")
        print(f"[C] {arm}: done in {time.perf_counter()-started:.0f}s", flush=True)


if __name__ == "__main__":
    main()
