# -*- coding: utf-8 -*-
"""plan/57 误召回分诊：Z255 交付是否由年门放宽引起（关/开开关 A/B 复跑）。"""
import asyncio, io, json, os, re, sys, time
from pathlib import Path
from types import SimpleNamespace
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
for k in [k for k in os.environ if "PROXY" in k.upper()]:
    os.environ.pop(k, None)
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
ROOT = Path(r"E:\GPT Researcher"); sys.path.insert(0, str(ROOT))
import httpx
from gpt_researcher.memory.episodic_memory import EpisodicMemoryManager, _extract_years
from gpt_researcher.memory.gate_llm import make_anthropic_gate_call
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore
from gpt_researcher.memory.rerank_client import RerankClient
for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+|MEMORY_QDRANT_URL|QDRANT_API_KEY)=(.*)$", line.strip())
    if m: os.environ.setdefault(m.group(1), m.group(2).strip())
v8 = {q["id"]: q for q in json.loads((ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work/frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]}
Q = v8["Z255"]["q"]
GATE_CFG = SimpleNamespace(fast_llm_model="glm-5.3-flash", fast_llm_provider="ark-anthropic", llm_kwargs={})
gate_call = make_anthropic_gate_call(model="glm-5.3-flash")
class E:
    def embed_query(self, t):
        with httpx.Client(trust_env=False, timeout=60.0) as c:
            r = c.post("http://127.0.0.1:11434/api/embed", json={"model": "bge-m3-cpu", "input": t})
            r.raise_for_status(); return r.json()["embeddings"][0]
async def one(release):
    mgr = EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name="gptr_memory_eval_v4_expanded2", vector_size=1024),
        embeddings=E(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True, llm_gate_call=gate_call, gate_cfg=GATE_CFG,
        top_k=3, token_budget=2000, selector_enabled=False, partial_fallback=False,
        judge_fail_closed=True, multifact_coverage=True, combination_check=True,
        freeze_usage=True, year_gate_multi_fact_release=release)
    t0 = time.perf_counter()
    rec = await mgr.recall(Q)
    yg = [m[:8] for r, m in (rec.dropped or []) if r == "year_gate"]
    return sorted(str(x)[:8] for x in (rec.memory_ids or [])), yg, round(time.perf_counter()-t0, 1)
async def main():
    rows = {"query_head": Q[:80], "query_years": sorted(_extract_years(Q)), "runs": []}
    print("查询年份:", rows["query_years"], flush=True)
    for release in (False, True):
        for i in range(2):
            d, yg, s = await one(release)
            rows["runs"].append({"release": release, "run": i + 1, "delivered": d,
                                 "year_gate_dropped": yg, "seconds": s})
            print(f"release={release} run{i+1}: delivered={d} year_gate_dropped={yg} sec={s}", flush=True)
    (ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work/z255_release_ab_probe.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
asyncio.run(main())
