# -*- coding: utf-8 -*-
import asyncio, io, json, os, re, sys
from types import SimpleNamespace
from pathlib import Path
sys.stdout=io.TextIOWrapper(sys.stdout.buffer,encoding="utf-8")
os.environ["NO_PROXY"]="localhost,127.0.0.1,::1"
ROOT=Path("E:/GPT Researcher"); sys.path.insert(0,str(ROOT))
import httpx
from gpt_researcher.memory.episodic_memory import EpisodicMemoryManager
from gpt_researcher.memory.gate_llm import make_anthropic_gate_call
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore
from gpt_researcher.memory.rerank_client import RerankClient
for line in (ROOT/".env").read_text(encoding="utf-8").splitlines():
    m=re.match(r"^(ARK_[A-Z_]+)=(.*)$",line.strip())
    if m: os.environ.setdefault(m.group(1),m.group(2).strip())
class Emb:
    def embed_query(self,text):
        with httpx.Client(trust_env=False,timeout=60) as c:
            r=c.post("http://127.0.0.1:11434/api/embed",json={"model":"bge-m3-cpu","input":text}); r.raise_for_status(); return r.json()["embeddings"][0]
gate=make_anthropic_gate_call(model="glm-5.3-flash")
cfg=SimpleNamespace(fast_llm_model="glm-5.3-flash",fast_llm_provider="ark-anthropic",llm_kwargs={})
mgr=EpisodicMemoryManager(store=QdrantEpisodicStore(collection_name="gptr_memory_eval_v4_expanded2",url="http://127.0.0.1:6333",vector_size=1024),embeddings=Emb(),scope="mem-v3",embedding_model="ollama:bge-m3",rerank=RerankClient(base_url="http://127.0.0.1:8081"),rerank_min_score=2.8,year_gate=True,llm_gate=True,llm_gate_call=gate,gate_cfg=cfg,top_k=3,token_budget=2000,selector_enabled=False,multifact_coverage=True,combination_check=True)
hard={q["id"]:q for q in json.load(open("E:/GPT Researcher/outputs/评测资产/长期情景记忆/v4/hard_questions/难题目-2026-11-16.json",encoding="utf-8"))["queries"]}
v8={q["id"]:q for q in json.load(open("E:/GPT Researcher/outputs/评测资产/长期情景记忆/v4/frozen/work/frozen_set_v8.json",encoding="utf-8"))["queries"]}
async def main():
    for qid in ["H27","H30","Z242","Z244","Z248","Z257"]:
        q=hard.get(qid) or v8[qid]
        r=await mgr.recall(q["q"])
        print(qid,"delivered",[x[:8] for x in r.memory_ids])
asyncio.run(main())
