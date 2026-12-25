# -*- coding: utf-8 -*-
"""plan/30+31 联合实验：受控兜底 + 判定失败关闭。

对照组：fallback=False / judge_fail_closed=False（旧行为）
处理组：fallback=True / judge_fail_closed=True
跑 positive 12、negative 6、L2 4、v8 无关 80、direct 5。

输出：frozen/work/partial_fallback_eval.json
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

from gpt_researcher.memory.episodic_memory import EpisodicMemoryManager
from gpt_researcher.memory.gate_llm import make_anthropic_gate_call
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore
from gpt_researcher.memory.rerank_client import RerankClient

W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
BLOCK = W / "partial_fallback_block.json"
OUT = W / "partial_fallback_eval.json"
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
short_summary = {r["id"][:8]: r["summary"] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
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


def make_manager(*, partial_fallback: bool, judge_fail_closed: bool) -> EpisodicMemoryManager:
    return EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name=COLLECTION, url="http://127.0.0.1:6333", vector_size=1024),
        embeddings=OllamaEmbeddings(),
        scope="mem-v3",
        embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"),
        rerank_min_score=2.8,
        year_gate=True,
        llm_gate=True,
        llm_gate_call=gate_call,
        gate_cfg=GATE_CFG,
        top_k=3,
        token_budget=2000,
        selector_enabled=False,
        partial_fallback=partial_fallback,
        judge_fail_closed=judge_fail_closed,
        multifact_coverage=True,
        combination_check=True,
        trace_sink=trace_sink,
        freeze_usage=True,
    )


SYSTEM = ("你是记忆问答助手。只依据提供的记忆回答用户查询；记忆没有所问事实时，明确说“记忆中没有该信息”，不要编造。"
          "回答要简洁，保留关键数字、年份、实体名。")


async def answer(query: str, mem_ids: list[str]) -> str:
    if not mem_ids:
        return ""
    blocks = "\n\n".join(f"[记忆{i+1}] {full_summary.get(m, '')}" for i, m in enumerate(mem_ids))
    user = f"用户查询：{query}\n\n可用记忆：\n{blocks}\n\n请只依据上述记忆回答。"
    text = await gate_call(
        messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
        max_tokens=4096,
        temperature=0.0,
    )
    return (text or "").strip()


async def run_item(manager, item, with_answer: bool) -> dict:
    events.clear()
    delivered: list[str] = []
    dropped = []
    error = ""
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
    return {
        "id": item["id"], "source": item["source"], "label": item.get("label"), "q": item["q"],
        "delivered": delivered, "delivered_short": [d[:8] for d in delivered],
        "empty": not delivered, "answer": ans,
        "latency_ms": recall_event.get("latency_ms"),
        "trace": list(events),
        "fallback": next((e for e in events if e.get("event") == "memory.partial_fallback"), None),
        "judge_fail_closed": next((e for e in events if e.get("event") == "memory.judge_fail_closed"), None),
        "error": error,
    }


def select_all():
    return block["positive"] + block["negative"] + block["l2"] + block["unrelated"] + block["direct"]


async def main() -> None:
    with httpx.Client(trust_env=False, timeout=5.0) as client:
        r = client.get(f"http://127.0.0.1:6333/collections/{COLLECTION}")
        r.raise_for_status()
        points = r.json()["result"]["points_count"]
        assert points == 238, points
        client.get("http://127.0.0.1:8081/healthz").raise_for_status()
        client.get("http://127.0.0.1:11434/api/tags").raise_for_status()
    print("preflight ok: qdrant 238 / rerank / ollama", flush=True)
    state = {"control": {}, "treatment": {}}
    if OUT.exists():
        state = json.loads(OUT.read_text(encoding="utf-8")).get("results", state)
    control_items = block["positive"] + block["negative"]
    treatment_items = select_all()
    ids_with_answer = {item["id"] for item in block["positive"] + block["direct"]}
    for arm, items, flags in (
        ("control", control_items, {"partial_fallback": False, "judge_fail_closed": False}),
        ("treatment", treatment_items, {"partial_fallback": True, "judge_fail_closed": True}),
    ):
        manager = make_manager(**flags)
        done = state.get(arm, {})
        print(f"== {arm}: {len(items)} items, done={len(done)}", flush=True)
        for i, item in enumerate(items, 1):
            if item["id"] in done:
                continue
            with_answer = item["id"] in ids_with_answer
            row = await run_item(manager, item, with_answer)
            done[item["id"]] = row
            state[arm] = done
            OUT.write_text(json.dumps({
                "config": {"collection": COLLECTION, "threshold": 2.8, "gate_pool": 12,
                           "multifact_coverage": True, "combination_check": True,
                           "selector_enabled": False},
                "results": state,
            }, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"[{arm} {i}/{len(items)}] {item['id']} delivered={len(row['delivered'])} "
                  f"fallback={bool(row['fallback'])} fail_closed={bool(row['judge_fail_closed'])} "
                  f"lat={row['latency_ms']}", flush=True)
    print("done", flush=True)


asyncio.run(main())
