# -*- coding: utf-8 -*-
"""plan/35：选择器/兜底 3 遍多数票实验。

控制臂：partial_fallback=False、judge_fail_closed=True（当前产品默认）。
处理臂：partial_fallback=True、judge_fail_closed=True、SELECTOR_PASSES=3（多数 2）。
查询：positive 12 + negative 6 + L2 4。输出 frozen/work/selector_3pass_eval.json。
"""
import asyncio
import io
import json
import os
import re
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

import httpx

from gpt_researcher.memory import episodic_memory
from gpt_researcher.memory.episodic_memory import EpisodicMemoryManager
from gpt_researcher.memory.gate_llm import make_anthropic_gate_call
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore
from gpt_researcher.memory.rerank_client import RerankClient

# plan/35 修订 1：3 遍多数票（2/3）
episodic.SELECTOR_PASSES = 3
episodic.SELECTOR_MAJORITY_VOTES = 2

W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
BLOCK = W / "partial_fallback_block.json"
OUT = W / "selector_3pass_eval.json"
DB = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"
COLLECTION = "gptr_memory_eval_v4_expanded2"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

block = json.loads(BLOCK.read_text(encoding="utf-8"))
conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row
full_summary = {r["id"]: r["summary"] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
conn.close()


class OllamaEmbeddings:
    def embed_query(self, text):
        with httpx.Client(trust_env=False, timeout=60.0) as client:
            r = client.post("http://127.0.0.1:11434/api/embed",
                            json={"model": "bge-m3-cpu", "input": text})
            r.raise_for_status()
            return r.json()["embeddings"][0]


GATE_CFG = SimpleNamespace(fast_llm_model="glm-5.3-flash", fast_llm_provider="ark-anthropic", llm_kwargs={})
gate_call = make_anthropic_gate_call(model="glm-5.3-flash")
events: list[dict] = []


def trace_sink(event: str, payload: dict) -> None:
    events.append({"event": event, **payload})


def make_manager(*, partial_fallback: bool) -> EpisodicMemoryManager:
    return EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name=COLLECTION, url="http://127.0.0.1:6333", vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True, llm_gate_call=gate_call, gate_cfg=GATE_CFG,
        top_k=3, token_budget=2000, selector_enabled=False,
        partial_fallback=partial_fallback, judge_fail_closed=True,
        multifact_coverage=True, combination_check=True,
        trace_sink=trace_sink, freeze_usage=True,
    )


SYSTEM = ("你是记忆问答助手。只依据提供的记忆回答用户查询；记忆没有所问事实时，明确说“记忆中没有该信息”，不要编造。"
          "回答要简洁，保留关键数字、年份、实体名。")


async def answer(query: str, mem_ids: list[str]) -> str:
    if not mem_ids:
        return ""
    blocks = "\n\n".join(f"[记忆{i+1}] {full_summary.get(m, '')}" for i, m in enumerate(mem_ids))
    user = f"用户查询：{query}\n\n可用记忆：\n{blocks}\n\n请只依据上述记忆回答。"
    text = await gate_call(messages=[{"role": "system", "content": SYSTEM},
                                     {"role": "user", "content": user}],
                           max_tokens=4096, temperature=0.0)
    return (text or "").strip()


async def run_item(manager, item, with_answer: bool) -> dict:
    events.clear()
    delivered, dropped, error = [], [], ""
    try:
        rec = await manager.recall(item["q"])
        delivered = list(rec.memory_ids or [])
        dropped = list(rec.dropped or [])
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    ans = ""
    if with_answer:
        try:
            ans = await answer(item["q"], delivered)
        except Exception as exc:
            error = (error + " | " if error else "") + f"answer: {type(exc).__name__}: {exc}"
    recall_event = next((e for e in events if e.get("event") == "memory.recall"), {})
    fb = next((e for e in events if e.get("event") == "memory.partial_fallback"), None)
    return {
        "id": item["id"], "label": item.get("label"), "q": item["q"],
        "delivered": delivered, "delivered_short": [d[:8] for d in delivered],
        "empty": not delivered, "answer": ans,
        "recall_latency_ms": recall_event.get("latency_ms"),
        "selector_latency_ms": (fb or {}).get("latency_ms"),
        "fallback": fb, "trace": list(events), "error": error,
    }


async def main() -> None:
    with httpx.Client(trust_env=False, timeout=5.0) as c:
        r = c.get(f"http://127.0.0.1:6333/collections/{COLLECTION}")
        r.raise_for_status()
        assert r.json()["result"]["points_count"] == 238
        c.get("http://127.0.0.1:8081/healthz").raise_for_status()
        c.get("http://127.0.0.1:11434/api/tags").raise_for_status()
    print("preflight ok", flush=True)
    items = block["positive"] + block["negative"] + block["l2"]
    answer_ids = {str(x["id"]) for x in block["positive"]}
    state = {"control": {}, "treatment": {}}
    if OUT.exists():
        state = json.loads(OUT.read_text(encoding="utf-8")).get("results", state)
    for arm, fallback in (("control", False), ("treatment", True)):
        manager = make_manager(partial_fallback=fallback)
        done = state.get(arm, {})
        print(f"== {arm} {len(items)} items done={len(done)}", flush=True)
        for i, item in enumerate(items, 1):
            key = str(item["id"])
            if key in done:
                continue
            row = await run_item(manager, item, key in answer_ids)
            done[key] = row
            state[arm] = done
            OUT.write_text(json.dumps({"config": {"selector_passes": 3, "majority": 2,
                                                  "partial_fallback": fallback,
                                                  "judge_fail_closed": True,
                                                  "collection": COLLECTION},
                                       "results": state}, ensure_ascii=False, indent=1),
                           encoding="utf-8")
            print(f"[{arm} {i}/{len(items)}] {key} delivered={len(row['delivered'])} "
                  f"selector_ms={row['selector_latency_ms']} answer={'ok' if row['answer'] else 'empty'}",
                  flush=True)
    print("DONE", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
