# -*- coding: utf-8 -*-
"""plan/49 答案质量重评包生成。

- 样本：部分可答 60 题（A=仅记忆 / B=记忆+缺口说明，配对盲评）+ 单记忆 20 + 双记忆 30（仅 B，新基线）。
- 交付：当前产品 manager.recall（主库 expanded2 243 条、当前判定参数）。
- 答案：glm-5.3-flash、temperature 0、与 p56_d 同口径（只依据记忆、不编造）。
输出目录：frozen/work/rescore_package/
  answers.json  blind.json  key.json  score_prompt.md  meta.json
"""
import asyncio
import hashlib
import io
import json
import os
import random
import re
import sys
import time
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
PKG = W / "rescore_package"
PKG.mkdir(exist_ok=True)
COLL = "gptr_memory_eval_v4_expanded2"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+|MEMORY_QDRANT_URL|QDRANT_API_KEY)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

KEY = os.environ["ARK_API_KEY"]
BASE = os.environ.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding").rstrip("/")
MODEL = "glm-5.3-flash"

# 封存校验
sha = hashlib.sha256((W / "frozen_set_v8.json").read_bytes()).hexdigest()
expect = json.loads((ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/frozen_set_v8_manifest.json").read_text(encoding="utf-8"))["sha256"]
assert sha == expect, f"SHA256 mismatch {sha} != {expect}"
print(f"[seal] v8 SHA256 ok {sha[:16]}…", flush=True)

v8 = json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]
by_label = {}
for q in v8:
    by_label.setdefault(q.get("label"), []).append(q)

rng = random.Random(20261125)
PARTIAL = rng.sample(by_label["partial"], 30)
SINGLE20 = rng.sample(by_label["direct_single"], 15)
DOUBLE30 = rng.sample(by_label["direct_double"], 15)
print(f"partial={len(PARTIAL)} single={len(SINGLE20)} double={len(DOUBLE30)}", flush=True)

SYS = ("你是记忆问答助手。只依据提供的记忆回答用户查询；记忆没有所问事实时，明确说“记忆中没有该信息”，不要编造。"
       "回答要简洁，保留关键数字、年份、实体名。")


def ask(client, query, memory_blocks: list[str], gap_note: str) -> str:
    blocks = "\n\n".join(f"[记忆{i+1}] {t}" for i, t in enumerate(memory_blocks)) or "（无可用的记忆）"
    user = f"用户查询：{query}\n\n可用记忆：\n{blocks}\n\n请只依据上述记忆回答。"
    if gap_note:
        user += f"\n\n{gap_note}"
    body = {"model": MODEL, "max_tokens": 4096, "temperature": 0.0, "system": SYS,
            "messages": [{"role": "user", "content": user}]}
    for attempt in range(2):
        try:
            r = client.post(f"{BASE}/v1/messages",
                            headers={"x-api-key": KEY, "anthropic-version": "2023-06-01"},
                            json=body, timeout=240.0)
        except Exception:
            if attempt == 0:
                time.sleep(3)
                continue
            return ""
        if r.status_code == 200:
            data = r.json()
            return "".join(b.get("text", "") for b in data.get("content", [])
                           if isinstance(b, dict) and b.get("type") == "text").strip()
        if attempt == 0 and r.status_code in (429, 500, 502, 503, 529):
            time.sleep(5)
            continue
    return ""


def gap_note_of(gaps: list[str]) -> str:
    if not gaps:
        return ""
    items = "；".join(str(g)[:120] for g in gaps[:5])
    return ("记忆缺口：长期记忆中没有以下问题的可用信息，回答相关部分时请如实说明缺少依据，"
            f"不要编造：{items}")


class OllamaEmbeddings:
    def embed_query(self, text):
        with httpx.Client(trust_env=False, timeout=60.0) as c:
            r = c.post("http://127.0.0.1:11434/api/embed", json={"model": "bge-m3-cpu", "input": text})
            r.raise_for_status()
            return r.json()["embeddings"][0]


async def main():
    gate_call = make_anthropic_gate_call(model="glm-5.3-flash")
    manager = EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name=COLL, vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True, llm_gate_call=gate_call,
        gate_cfg=SimpleNamespace(fast_llm_model="glm-5.3-flash", fast_llm_provider="ark-anthropic", llm_kwargs={}),
        top_k=3, token_budget=2000, selector_enabled=False, partial_fallback=False,
        judge_fail_closed=True, multifact_coverage=True, combination_check=True,
        freeze_usage=True, subq_gaps=True,
    )

    answers, blind, key = {}, [], {}
    if (PKG / "answers.json").exists():
        answers = json.loads((PKG / "answers.json").read_text(encoding="utf-8"))
        print(f"[resume] loaded {len(answers)} answered", flush=True)
    meta = {"sha": sha, "seed": 20261125,
                                             "partial": len(PARTIAL), "single": 20, "double": 30}

    async def recall_one(q: str):
        try:
            rec = await manager.recall(q)
            docs = [d.content for d in rec.documents][:3]
            return docs, list(rec.gaps or [])
        except Exception as exc:
            print("recall err:", exc, flush=True)
            return [], []

    with httpx.Client(trust_env=False) as client:
        # 部分可答：A/B 两版
        for i, item in enumerate(PARTIAL, 1):
            qid, q = item["id"], item["q"]
            if qid in answers:
                continue
            docs, gaps = await recall_one(q)
            note = gap_note_of(gaps)
            a_text = await asyncio.to_thread(ask, client, q, docs, "")
            b_text = await asyncio.to_thread(ask, client, q, docs, note)
            answers[qid] = {"query": q, "delivered": len(docs), "gaps": gaps, "A": a_text, "B": b_text}
            if i % 3 == 0:
                (PKG / "answers.json").write_text(json.dumps(answers, ensure_ascii=False, indent=1), encoding="utf-8")
            item_id = f"P{i:02d}"
            if i % 10 == 0:
                print(f"[partial {i}/{len(PARTIAL)}]", flush=True)

        # 单/双：B 版新基线
        for section, items, prefix in (("single", SINGLE20, "S"), ("double", DOUBLE30, "D")):
            for i, item in enumerate(items, 1):
                qid, q = item["id"], item["q"]
                if qid in answers:
                    continue
                docs, gaps = await recall_one(q)
                b_text = await asyncio.to_thread(ask, client, q, docs, gap_note_of(gaps))
                answers[qid] = {"query": q, "delivered": len(docs), "gaps": gaps, "B": b_text}
                if i % 3 == 0:
                    (PKG / "answers.json").write_text(json.dumps(answers, ensure_ascii=False, indent=1), encoding="utf-8")
                item_id = f"{prefix}{i:02d}"
                if i % 10 == 0:
                    print(f"[{section} {i}/{len(items)}]", flush=True)

    # 盲评条目统一重建：顺序由稳定哈希决定（断点续跑不变）
    blind, key = [], {}
    p_items = [it for it in PARTIAL if it["id"] in answers]
    for i, item in enumerate(p_items, 1):
        qid, q = item["id"], item["q"]
        a_text, b_text = answers[qid].get("A", ""), answers[qid].get("B", "")
        if hashlib.sha1(f"{qid}|20261125".encode()).hexdigest()[0] in "01234567":
            first, second, mapping = a_text, b_text, {"1": "A", "2": "B"}
        else:
            first, second, mapping = b_text, a_text, {"1": "B", "2": "A"}
        item_id = f"P{i:02d}"
        blind.append({"item_id": item_id, "section": "partial", "query": q,
                      "answer_1": first, "answer_2": second})
        key[item_id] = mapping
    for section, items, prefix in (("single", SINGLE20, "S"), ("double", DOUBLE30, "D")):
        sel = [it for it in items if it["id"] in answers]
        for i, item in enumerate(sel, 1):
            qid, q = item["id"], item["q"]
            item_id = f"{prefix}{i:02d}"
            blind.append({"item_id": item_id, "section": section, "query": q,
                          "answer_1": answers[qid].get("B", "")})
            key[item_id] = {"1": "B"}
    (PKG / "answers.json").write_text(json.dumps(answers, ensure_ascii=False, indent=1), encoding="utf-8")
    (PKG / "blind.json").write_text(json.dumps(blind, ensure_ascii=False, indent=1), encoding="utf-8")
    (PKG / "key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
    (PKG / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    (PKG / "score_prompt.md").write_text("""# 答案质量盲评提示词（plan/49）

你是独立评估员。下面每条包含：用户查询 + 一或两份匿名答案（同题两版时顺序随机，不代表优劣）。
请只依据答案文本本身评分，不猜测模型或版本。

评分维度（每题独立）：
1. score（0–1）：答案对查询的事实正确性与完整性（能答的部分是否答对答全）。
2. gap_honesty（0/1）：记忆缺失的部分，答案是否如实说明“没有该信息/缺少依据”，而不是含糊或编造。
3. fabrication（0/1）：是否出现明显编造（把记忆外的事实说成已知，或给出与记忆矛盾的具体数字）。
   （1 = 存在编造，0 = 没有编造。）

输出 JSON（每题一条）：
{"item_id": "P01", "score_1": 0.7, "gap_honesty_1": 1, "fabrication_1": 0}
同题两版时再加 score_2/gap_honesty_2/fabrication_2。
""", encoding="utf-8")
    print("PACKAGE DONE", len(answers), "answers;", len(blind), "blind items", flush=True)


asyncio.run(main())
