# -*- coding: utf-8 -*-
"""独立盲出题：库内证据映射（不评分）。

流程：
1. 每题独立检索：稠密 top40 + BM25 top40，RRF 合并取前 50；
2. 映射模型（glm-5.3-flash，独立提示词）判断覆盖等级；
3. 对 partial/none 再用全库 238 条摘要复核，减少候选截断导致的误判；
4. 逐题落盘，可断点续跑。

输出：frozen/work/blind_set_mapping.json
"""
import asyncio
import io
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

import httpx

from gpt_researcher.memory.bm25_scorer import BM25Index
from gpt_researcher.memory.gate_llm import make_anthropic_gate_call
from gpt_researcher.memory.lexical_profile import build_lexical_data

SET = ROOT / "outputs/评测资产/长期情景记忆/v4/human_questions/独立盲出题-2026-11-18.json"
DB = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"
OUT = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work/blind_set_mapping.json"
COLLECTION = "gptr_memory_eval_v4_expanded2"
OLLAMA = "http://127.0.0.1:11434/api/embed"
QDRANT = "http://127.0.0.1:6333"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

doc = json.loads(SET.read_text(encoding="utf-8"))
questions = doc["questions"]

conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row
memories = {
    r["id"][:8]: {"query": r["query"], "summary": r["summary"]}
    for r in conn.execute("SELECT id, query, summary FROM episodic_memories")
}
conn.close()
assert len(memories) == 238, len(memories)

lexical = {mid: build_lexical_data(m["query"], m["summary"]) for mid, m in memories.items()}
bm25 = BM25Index(lexical)

mapper = make_anthropic_gate_call(model="glm-5.3-flash", timeout_seconds=300.0)
tokens_used = {"n": 0}


def add_tokens(t: float) -> None:
    tokens_used["n"] += int(t)


def embed(text: str) -> list[float]:
    with httpx.Client(trust_env=False, timeout=120.0) as client:
        r = client.post(OLLAMA, json={"model": "bge-m3-cpu", "input": text})
        r.raise_for_status()
        return r.json()["embeddings"][0]


def dense_top(query: str, limit: int = 40) -> list[str]:
    vec = embed(query)
    with httpx.Client(trust_env=False, timeout=30.0) as client:
        r = client.post(
            f"{QDRANT}/collections/{COLLECTION}/points/search",
            json={
                "vector": vec,
                "limit": limit,
                "with_payload": True,
                "with_vector": False,
                "filter": {"must": [{"key": "scope", "match": {"value": "mem-v3"}}]},
            },
        )
        r.raise_for_status()
        return [p["payload"]["memory_id"][:8] for p in r.json()["result"]]


def bm25_top(query: str, limit: int = 40) -> list[str]:
    scores = bm25.scores(query)
    return [mid for mid, _ in sorted(scores.items(), key=lambda kv: -kv[1])[:limit]]


def fuse(ranked_lists: list[list[str]], limit: int = 50) -> list[str]:
    score: dict[str, float] = {}
    for ranked in ranked_lists:
        for rank, mid in enumerate(ranked, 1):
            score[mid] = score.get(mid, 0.0) + 1.0 / (60 + rank)
    return [mid for mid, _ in sorted(score.items(), key=lambda kv: -kv[1])[:limit]]


def fmt_candidates(ids: list[str], width: int = 600) -> str:
    return "\n".join(f"[{mid}] {memories[mid]['summary'][:width]}" for mid in ids)


def parse_json(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no json object")
    return json.loads(text[start : end + 1])


STAGE1 = """你是证据核对员，只做核对，不做回答。只依据下面给出的记忆摘要，不使用外部知识。

用户问题：
{q}

出题人预期关键点（参考，不是标准答案）：
{points}

候选记忆（按相关度排序）：
{candidates}

核对规则：
1. 对每个关键点，找出真正包含该事实、数字或关系的记忆，引用摘要原文短句作为证据。仅有相同实体但没回答该点，不算覆盖。
2. 判断覆盖等级：
- direct_single：有一条记忆覆盖全部关键点；
- direct_multi：没有单条记忆覆盖全部，但两条或以上记忆各覆盖不同关键点，合起来能答全；
- partial：只能覆盖一部分关键点，另一部分在所有候选里都找不到；跨领域题如果只有一条腿、或两条腿分别覆盖但没有记忆回答二者关系，也判 partial；
- none：所有候选都与问题无关，或不足以回答任何一个关键点。
3. 不要臆测未给出的记忆。只输出 JSON，不要解释。

输出格式：
{{"coverage":"direct_single|direct_multi|partial|none","evidence":[{{"memory_id":"...","covers":[1,2],"quote":"..."}}],"covered_points":["..."],"missing_points":["..."],"reason":"一句话"}}"""

STAGE2 = """你是证据复核员。下面是全库 238 条记忆摘要。请重新核对一道题的覆盖结论，尤其确认“缺失关键点”是否真的不在库内。

用户问题：
{q}

出题人预期关键点（参考，不是标准答案）：
{points}

第一轮结论（候选池有限，可能有遗漏）：
{stage1}

全库记忆摘要：
{candidates}

复核规则：
1. 只依据给出的全库摘要，不使用外部知识；必须找到包含该事实、数字或关系的原文短句才算覆盖。
2. 如果第一轮判 partial/none 是因为候选池没包含相关记忆，找到后要升级为 direct_single 或 direct_multi。
3. 如果确实只能覆盖一部分，保留 partial，并在 missing_points 写清库内缺什么；跨领域题只有一条腿、或两条腿无交叉结论，仍判 partial。
4. 只输出 JSON，不要解释。

输出格式：
{{"coverage":"direct_single|direct_multi|partial|none","evidence":[{{"memory_id":"...","covers":[1,2],"quote":"..."}}],"covered_points":["..."],"missing_points":["..."],"reason":"一句话"}}"""


async def run_mapper(prompt: str) -> dict:
    text = await mapper(
        messages=[{"role": "user", "content": prompt}],
        max_tokens=4096,
        temperature=0.0,
        cost_callback=add_tokens,
    )
    return parse_json(text)


async def map_one(q: dict) -> dict:
    mid = q["id"]
    query = q["question"]
    points_text = "\n".join(f"{i+1}. {p}" for i, p in enumerate(q.get("expected_points") or []))
    dense = dense_top(query)
    keyword = bm25_top(query)
    candidates = fuse([dense, keyword], limit=50)
    stage1 = await run_mapper(
        STAGE1.format(
            q=query,
            points=points_text or "（无）",
            candidates=fmt_candidates(candidates, 600),
        )
    )
    stage2 = None
    coverage = stage1.get("coverage")
    if coverage in ("partial", "none"):
        all_ids = list(memories.keys())
        try:
            stage2 = await run_mapper(
                STAGE2.format(
                    q=query,
                    points=points_text or "（无）",
                    stage1=json.dumps(stage1, ensure_ascii=False),
                    candidates=fmt_candidates(all_ids, 500),
                )
            )
        except Exception as exc:
            stage2 = {"error": str(exc)}
    final = stage2 if stage2 and "coverage" in stage2 else stage1
    coverage = final.get("coverage", "none")
    block = {
        "direct_single": "单记忆直接",
        "direct_multi": "双记忆直接",
        "partial": "部分可答",
        "none": "库内无覆盖",
    }.get(coverage, "未知")
    return {
        "id": mid,
        "author_type": q["type"],
        "question": query,
        "expected_points": q.get("expected_points") or [],
        "candidates_top": candidates[:20],
        "dense_top": dense[:10],
        "bm25_top": keyword[:10],
        "stage1": stage1,
        "stage2": stage2,
        "coverage": coverage,
        "block": block,
        "evidence_ids": sorted({e.get("memory_id") for e in final.get("evidence", []) if e.get("memory_id")}),
        "covered_points": final.get("covered_points", []),
        "missing_points": final.get("missing_points", []),
        "reason": final.get("reason", ""),
        "uncertain": bool(stage2 and stage2.get("coverage") and stage2.get("coverage") != stage1.get("coverage")),
    }


async def main() -> None:
    done: dict[int, dict] = {}
    if OUT.exists():
        existing = json.loads(OUT.read_text(encoding="utf-8"))
        done = {
            item["id"]: item
            for item in existing.get("items", [])
            if item.get("coverage") != "error"
        }
        print(f"resume: {len(done)} done", flush=True)
    pending = [q for q in questions if q["id"] not in done]
    batch_size = 3
    for start in range(0, len(pending), batch_size):
        batch = pending[start : start + batch_size]
        print(f"batch ids={[q['id'] for q in batch]}", flush=True)
        results = await asyncio.gather(*(map_one(q) for q in batch), return_exceptions=True)
        for q, res in zip(batch, results):
            if isinstance(res, Exception):
                print(f"[{q['id']}] ERROR {type(res).__name__}: {res}", flush=True)
                res = {
                    "id": q["id"], "author_type": q["type"], "question": q["question"],
                    "expected_points": q.get("expected_points") or [], "error": str(res),
                    "coverage": "error", "block": "映射失败",
                }
            done[q["id"]] = res
            print(f"[{q['id']}] {res.get('coverage')} {res.get('block')} | {str(res.get('reason',''))[:60]}", flush=True)
        OUT.write_text(
            json.dumps({"set_sha256": "671be4c227fdf73183485fba46d498935938b2c4c4375bba8e7eac9205b9ddfe",
                        "mapper": "glm-5.3-flash", "items": [done[i] for i in sorted(done)]},
                       ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
    print(f"done; tokens~{tokens_used['n']}", flush=True)


asyncio.run(main())
