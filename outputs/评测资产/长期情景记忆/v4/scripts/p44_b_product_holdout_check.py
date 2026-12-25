# -*- coding: utf-8 -*-
"""产品级冒烟：用 agent.py 同款装配的 EpisodicMemoryManager（默认配置已含 MEMORY_MULTI_RETURN=true）
对 90 条记忆库跑真实查询，验证多记忆交付 + 判定截断修复在产品路径生效。

查询取 frozen_set_v6 的 3 条（双记忆 2 条 + 无关 1 条），不改动任何评测产物。
"""
import asyncio
import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

import os
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"

from gpt_researcher.config.config import Config
from gpt_researcher.memory import Memory
from gpt_researcher.memory.episodic_memory import EpisodicMemoryManager
from gpt_researcher.memory.gate_llm import make_anthropic_gate_call
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore
from gpt_researcher.memory.rerank_client import RerankClient
import json

# 手动加载 .env（产品服务端由 dotenv 装载；冒烟脚本直接起 Config 需先注入环境变量）
# EMBEDDING 强制指向 bge-m3-cpu：90 条评测库的向量与词法按该模型写入（与评测管线同口径）
for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line and line.split("=", 1)[0].strip() in (
        "EMBEDDING", "EMBEDDING_KWARGS", "OLLAMA_BASE_URL", "OPENAI_API_KEY",
        "ARK_API_KEY", "ARK_BASE_URL", "ARK_GATE_MODEL",
    ):
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())
os.environ["EMBEDDING"] = "ollama:bge-m3-cpu"

cfg = Config()
json_handler_events = []


def trace_sink(name, data):
    json_handler_events.append((name, data))


# 覆盖库指向 90 条评测库（产品代码路径不变，只换集合与 scope）
COLLECTION = "gptr_memory_eval_v4_expanded2"
SCOPE = "mem-v3"

memory = Memory(cfg.embedding_provider, cfg.embedding_model, **getattr(cfg, "embedding_kwargs", {}))
manager = EpisodicMemoryManager(
    store=QdrantEpisodicStore(
        collection_name=COLLECTION,
        url=getattr(cfg, "memory_qdrant_url", "http://127.0.0.1:6333"),
        vector_size=int(getattr(cfg, "memory_vector_size", 1024)),
    ),
    embeddings=memory.get_embeddings(),
    scope=SCOPE,
    # 库内记录的模型元数据字符串（评测管线约定 ollama:bge-m3）；查询向量实际来自 .env 的 bge-m3-cpu。
    # 产品自有集合（gptr_episodic_v1）写入与查询用同一配置，不存在此拆分——这是评测库的历史口径。
    embedding_model="ollama:bge-m3",
    summarize=None,
    rerank=RerankClient(base_url=getattr(cfg, "memory_rerank_url", "http://127.0.0.1:8081")),
    rerank_min_score=getattr(cfg, "memory_rerank_min_score", None),
    year_gate=bool(getattr(cfg, "memory_year_gate", False)),
    llm_gate=bool(getattr(cfg, "memory_llm_gate", False)),
    llm_gate_call=(
        make_anthropic_gate_call(model=getattr(cfg, "memory_llm_gate_model", None))
        if getattr(cfg, "memory_llm_gate_provider", "") == "ark-anthropic"
        else None
    ),
    gate_cfg=cfg,
    freeze_usage=True,  # 冒烟不改使用统计
    trace_sink=trace_sink,
    # 与 agent.py 的多记忆返回装配完全一致（开关默认已开）
    top_k=(
        int(getattr(cfg, "memory_multi_return_top_k", 3))
        if getattr(cfg, "memory_multi_return", False)
        else None
    ),
    token_budget=(
        int(getattr(cfg, "memory_multi_return_token_budget", 2000))
        if getattr(cfg, "memory_multi_return", False)
        else None
    ),
)

v6 = json.loads((ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work/frozen_set_v6.json").read_text(encoding="utf-8"))
v6q = {q["id"]: q for q in v6["queries"]}
SMOKE = [q["id"] for q in v6["queries"]]  # 全量 80 条留出集

async def main():
    out = {}
    for qid in SMOKE:
        q = v6q[qid]
        events_before = len(json_handler_events)
        result = await manager.recall(q["q"])
        ev = set(q.get("evidence") or [])
        got = {m[:8] for m in result.memory_ids}
        trace = [d for n, d in json_handler_events[events_before:] if n == "memory.recall"]
        tr = trace[-1] if trace else {}
        print(f"[{qid}] {q['q'][:42]}")
        print(f"    label={q['label']} 交付 {len(result.memory_ids)} 条 {sorted(got)} | 证据 {sorted(ev)} 命中 {len(ev & got)}/{len(ev)} | tokens={result.tokens}")
        print(f"    trace: multi_return={tr.get('multi_return')} top_k={tr.get('top_k')} budget={tr.get('token_budget')}")
        dropped = {}
        for kind, _mid in result.dropped:
            dropped[kind] = dropped.get(kind, 0) + 1
        if dropped:
            print(f"    丢弃分布: {dropped}")
        out[qid] = {"label": q["label"], "delivered": sorted(got), "tokens": result.tokens,
                    "fail_open": any(name == "memory.error" and data.get("stage") == "recall.llm_gate" for name, data in json_handler_events[events_before:])}
        for name, data in json_handler_events[events_before:]:
            if name == "memory.error":
                print(f"    error: {data.get('stage')}: {str(data.get('error'))[:80]}")
    (ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work/frozen_v6_product_delivery.json").write_text(
        json.dumps({"note": "产品真实召回路径（默认配置，多记忆返回开启）在 v6 全量 80 条上的交付，与评测管线对账用。", "rows": out},
                   ensure_ascii=False, indent=1), encoding="utf-8")
    print("saved -> frozen/work/frozen_v6_product_delivery.json")

asyncio.run(main())
