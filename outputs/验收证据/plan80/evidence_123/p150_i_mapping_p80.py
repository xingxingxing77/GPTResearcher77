# -*- coding: utf-8 -*-
"""Independent semantic mapping from frozen sub-questions to product facets."""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import time
from pathlib import Path

import httpx
from dotenv import dotenv_values
from openai import AsyncOpenAI


ROOT = Path(__file__).resolve().parents[3]
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5" / "frozen"
BASE = ROOT / "outputs" / "plan80" / "evidence_123"
WORK = BASE / "work"
MODEL = "deepseek-v4.1-flash"


MAP_PROMPT = """你是独立的方面映射员。下面每项材料包含 task_id、冻结小问题 sub_questions，以及产品拆出的 facets（带 facet_index）。
请只做语义对应：为每个冻结小问题找出真正对应同一项信息需求的 facet_index。
不要看答案、状态、检索结果或报告，不要评价产品好坏。可以有多个 facet 对应一个子问题，也可以为空。
只输出 JSON：{"mappings":[{"task_id":"PD01","subq_id":"PD01-S1","facet_indexes":[0]}]}。
每个输入子问题都必须逐条输出。
材料："""


ADJ_PROMPT = """你是独立映射最终裁定者。下面有冻结小问题、产品 facets，以及甲和乙给出的 facet_index 映射。
请只看语义是否指向同一项信息需求，给出最终映射。不要看答案或状态。
只输出 JSON：{"mappings":[{"task_id":"...","subq_id":"...","facet_indexes":[0]}]}。
争议材料："""


async def ask(client: AsyncOpenAI, materials: list[dict], prompt: str, session: str) -> dict:
    started = time.time()
    response = await client.chat.completions.create(
        model=MODEL,
        messages=[{"role": "user", "content": prompt + json.dumps(materials, ensure_ascii=False)}],
        temperature=0,
        max_tokens=65536,
        reasoning_effort="low",
        response_format={"type": "json_object"},
    )
    raw = str(response.choices[0].message.content or "")
    payload = json.loads(raw)
    return {
        "session": session,
        "model_returned": getattr(response, "model", None),
        "ratings": payload.get("mappings") or [],
        "raw": raw,
        "usage": {
            "prompt_tokens": response.usage.prompt_tokens if response.usage else 0,
            "completion_tokens": response.usage.completion_tokens if response.usage else 0,
            "total_tokens": response.usage.total_tokens if response.usage else 0,
        },
        "seconds": round(time.time() - started, 3),
    }


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pass-no", type=int, choices=[1, 2], required=True)
    args = parser.parse_args()
    env = dotenv_values(ROOT / ".env")
    if (env.get("OPENCODE_MODEL") or MODEL).strip() != MODEL:
        raise SystemExit("OPENCODE_MODEL mismatch")
    out_root = "p80a"
    prefix = "P80A"
    tasks = json.loads((FROZEN / "tasks.json").read_text(encoding="utf-8"))["tasks"]
    materials = []
    for task in tasks:
        unit = f"{prefix}_{task['task_id']}_on"
        meta = json.loads((WORK / out_root / unit / "meta.json").read_text(encoding="utf-8"))
        facets = (meta.get("task_state") or {}).get("facets") or []
        materials.append(
            {
                "task_id": task["task_id"],
                "sub_questions": [
                    {"subq_id": sub["subq_id"], "text": sub["text"]}
                    for sub in task["sub_questions"]
                ],
                "facets": [
                    {"facet_index": index, "text": facet.get("text", "")}
                    for index, facet in enumerate(facets)
                ],
            }
        )
    shuffled = list(materials)
    random.Random(7900 + args.pass_no).shuffle(shuffled)
    client = AsyncOpenAI(
        base_url=env["OPENCODE_BASE_URL"].rstrip("/"),
        api_key=env["OPENCODE_API_KEY"],
        http_client=httpx.AsyncClient(trust_env=False, timeout=600),
        default_headers={"x-opencode-session": f"gpt-researcher-plan79-mapping-{args.pass_no}"},
    )
    rater_a = await ask(client, materials, MAP_PROMPT, "A")
    rater_b = await ask(client, shuffled, MAP_PROMPT, "B")
    key = lambda row: f"{row.get('task_id')}|{row.get('subq_id')}"
    by_a = {key(row): list(row.get("facet_indexes") or []) for row in rater_a["ratings"]}
    by_b = {key(row): list(row.get("facet_indexes") or []) for row in rater_b["ratings"]}
    expected_keys = [
        f"{task['task_id']}|{sub['subq_id']}"
        for task in tasks
        for sub in task["sub_questions"]
    ]
    disputes = [item for item in expected_keys if by_a.get(item) != by_b.get(item)]
    adjudication = None
    if disputes:
        by_material = {row["task_id"]: row for row in materials}
        materials_c = []
        for item in disputes:
            task_id, subq_id = item.split("|", 1)
            material = by_material[task_id]
            subq = next(row for row in material["sub_questions"] if row["subq_id"] == subq_id)
            materials_c.append(
                {
                    "task_id": task_id,
                    "subq": subq,
                    "facets": material["facets"],
                    "rater_a": by_a.get(item),
                    "rater_b": by_b.get(item),
                }
            )
        adjudication = await ask(client, materials_c, ADJ_PROMPT, "C")
    by_c = {key(row): list(row.get("facet_indexes") or []) for row in ((adjudication or {}).get("ratings") or [])}
    consensus = {
        item: by_a.get(item) if by_a.get(item) == by_b.get(item) else by_c.get(item)
        for item in expected_keys
    }
    result = {
        "model": MODEL,
        "reasoning_effort": "low",
        "identity_source": "provider response metadata",
        "pass": args.pass_no,
        "summary": {
            "sub_questions": len(expected_keys),
            "rater_a_complete": sum(1 for item in expected_keys if item in by_a),
            "rater_b_complete": sum(1 for item in expected_keys if item in by_b),
            "agreement": sum(1 for item in expected_keys if by_a.get(item) == by_b.get(item)),
            "disagreement_count": len(disputes),
            "disputes": disputes,
            "consensus_complete": sum(1 for value in consensus.values() if value is not None),
            "models_returned": sorted(
                {
                    model
                    for part in (rater_a, rater_b, adjudication)
                    if part
                    for model in [part.get("model_returned")]
                    if model
                }
            ),
        },
        "rater_a": rater_a,
        "rater_b": rater_b,
        "adjudication": adjudication,
        "consensus": consensus,
    }
    target = BASE / "mapping" / "p80a.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=1))
    if result["summary"]["consensus_complete"] != len(expected_keys):
        raise SystemExit(1)
    if result["summary"]["models_returned"] != [MODEL]:
        raise SystemExit(2)


if __name__ == "__main__":
    asyncio.run(main())
