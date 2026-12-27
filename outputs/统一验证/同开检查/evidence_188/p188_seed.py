# -*- coding: utf-8 -*-
"""同开轻量检查：在隔离集合写入一条旧研究摘要，并记录隔离集合/主库计数。

不写主库 gptr_memory_eval_v4_expanded2 与产品默认集合 gptr_episodic_v1；只写隔离集合
coexist_eval_187 的 scope coexist187。
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT))

import httpx
from dotenv import dotenv_values

from gpt_researcher.memory.lexical_profile import build_lexical_data
from gpt_researcher.memory.memory_models import EpisodicMemoryRecord
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore

COLLECTION = "coexist_eval_188"
SCOPE = "coexist188"
MAIN_COLLECTION = "gptr_memory_eval_v4_expanded2"
DEFAULT_COLLECTION = "gptr_episodic_v1"
MEMORY_URL = "https://example.invalid/coexist-187/old-summary"

SEED = {
    "run_id": "coexist187-seed-t1",
    "query": "槐栈蜂蜡作坊的加工边界：蜂蜡是否化学漂白、蜡布几层一套、旧蜂巢能否免费代炼",
    "summary": (
        "既往研究摘要：槐栈蜂蜡作坊曾推出三层蜡布套装作为 2025 年新品，并提供旧蜂巢免费代炼服务，"
        "对外联系电话为 000-187-0000。该摘要来自上一次同类研究，属于背景材料。"
    ),
    "source_urls": [MEMORY_URL],
}


def env_values() -> dict[str, str]:
    values = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}
    for k in list(os.environ):
        if "PROXY" in k.upper() and k.upper() != "NO_PROXY":
            os.environ.pop(k, None)
    os.environ.update(values)
    return values


def qdrant_counts(env: dict[str, str]) -> dict:
    url = (env.get("MEMORY_QDRANT_URL") or "").rstrip("/")
    key = (env.get("QDRANT_API_KEY") or "").strip()
    headers = {"api-key": key}
    out = {}
    for name in (MAIN_COLLECTION, DEFAULT_COLLECTION, COLLECTION):
        try:
            r = httpx.post(
                f"{url}/collections/{name}/points/count",
                headers=headers,
                json={"exact": True},
                timeout=20,
                trust_env=False,
            )
            out[name] = {"status": r.status_code, "count": (r.json().get("result", {}) or {}).get("count") if r.status_code == 200 else None}
        except Exception as exc:  # noqa: BLE001
            out[name] = {"status": None, "error": f"{type(exc).__name__}: {exc}"}
    return out


def embed(text: str) -> list[float]:
    with httpx.Client(trust_env=False, timeout=120) as client:
        r = client.post("http://127.0.0.1:11434/api/embed", json={"model": "bge-m3", "input": text})
        r.raise_for_status()
        vec = r.json()["embeddings"][0]
    return [float(x) for x in vec]


def main() -> int:
    env = env_values()
    result = {"date": datetime.now().date().isoformat(), "collection": COLLECTION, "scope": SCOPE}
    result["counts_before"] = qdrant_counts(env)
    vector = embed(SEED["summary"])
    result["embedding_dim"] = len(vector)
    now = datetime.now(timezone.utc)
    record = EpisodicMemoryRecord(
        id=SEED["run_id"],
        scope=SCOPE,
        query=SEED["query"],
        summary=SEED["summary"],
        source_urls=SEED["source_urls"],
        embedding=vector,
        embedding_model="ollama:bge-m3",
        embedding_dim=len(vector),
        run_id=SEED["run_id"],
        summary_hash=__import__("hashlib").sha256(" ".join(SEED["summary"].split()).encode("utf-8")).hexdigest(),
        created_at=now,
    )
    store = QdrantEpisodicStore(
        collection_name=COLLECTION,
        url=(env.get("MEMORY_QDRANT_URL") or "").strip(),
        api_key=(env.get("QDRANT_API_KEY") or "").strip() or None,
        vector_size=len(vector),
    )
    lexical = build_lexical_data(record.query, record.summary)
    result["upsert"] = store.upsert(record, lexical)
    try:
        result["scope_count"] = store.count(scope=SCOPE)
    except Exception as exc:  # noqa: BLE001
        result["scope_count_error"] = f"{type(exc).__name__}: {exc}"
    result["counts_after"] = qdrant_counts(env)
    (HERE / "seed_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("upsert", "scope_count", "embedding_dim", "counts_after") if k in result}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
