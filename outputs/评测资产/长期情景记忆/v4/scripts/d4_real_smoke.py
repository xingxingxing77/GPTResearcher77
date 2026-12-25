# -*- coding: utf-8 -*-
"""D4 真实链路冒烟：真实 BGE-M3 嵌入 + 真实重排容器 + gptr_memory_eval_v4 评测集合。

- 门槛未标定：冒烟用临时放行门槛（-15），仅供链路验证，不是产品配置；
- freeze_usage=True：评测集合冻结使用计数；
- 只读召回，不写入。
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO_ROOT))

from gpt_researcher.memory.episodic_memory import EpisodicMemoryManager  # noqa: E402
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore  # noqa: E402
from gpt_researcher.memory.rerank_client import RerankClient  # noqa: E402

QDRANT_URL = "http://127.0.0.1:6333"
EVAL_COLLECTION = "gptr_memory_eval_v4"
RERANK_URL = "http://127.0.0.1:8081"
OLLAMA_URL = "http://127.0.0.1:11434"
EMBED_MODEL = "bge-m3"


class OllamaEmbeddings:
    """管理器所需的 embed_query 接口包装（同步）。"""

    def embed_query(self, text: str) -> list[float]:
        response = httpx.post(
            f"{OLLAMA_URL}/api/embed",
            json={"model": EMBED_MODEL, "input": text},
            timeout=15.0,
        )
        response.raise_for_status()
        embeddings = response.json()["embeddings"]
        return embeddings[0]


async def main() -> None:
    store = QdrantEpisodicStore(
        collection_name=EVAL_COLLECTION, url=QDRANT_URL, vector_size=1024
    )
    manager = EpisodicMemoryManager(
        store=store,
        embeddings=OllamaEmbeddings(),
        scope="mem-v3",
        embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url=RERANK_URL),
        rerank_min_score=-15.0,  # 冒烟放行门槛；正式门槛 D6 标定
        freeze_usage=True,
    )

    queries = [
        "2025年全球电动车销量数据",
        "本地大模型部署需要什么硬件配置",
        "完全无关的量子烹饪学",
    ]
    for query in queries:
        started = time.perf_counter()
        result = await manager.recall(query)
        elapsed = time.perf_counter() - started
        print(f"=== query: {query}")
        print(
            f"kept={len(result.documents)} tokens={result.tokens} "
            f"latency={elapsed:.2f}s memory_ids={result.memory_ids}"
        )
        for document, score in zip(result.documents, result.scores):
            print(f"  score={score:.3f} title={document.title[:60]}")
        print(f"  dropped reasons: {sorted({reason for reason, _ in result.dropped})}")

    # 使用计数冻结验证
    hit = store.get_by_memory_id(result.memory_ids[0], scope="mem-v3") if result.memory_ids else None
    print(f"freeze_usage_check: last_hit_use_count={hit.record.use_count if hit else 'n/a'}")


if __name__ == "__main__":
    asyncio.run(main())
