# -*- coding: utf-8 -*-
"""plan/81 方向门第二步：给 PE03、PE10 两题的标准小问和这次拆出的小问对号。

做法沿用报告 120 的对号脚本（outputs/plan80/evidence_123/p150_i_mapping_p80.py）：
直接请指定模型 deepseek-v4.1-flash（思考强度 low）做语义对应；两位互不通气的对号员
各看一遍（材料顺序不同），两人结论不同的条目交第三位裁定；提示词、原始返回、
返回的模型名、token 用量和估算花费都存档。对号员只看标准小问和拆出的小问，
不看答案、检索结果和报告。

终端只打印条数和题号，不打印小问文字。

用法：
    .venv/Scripts/python.exe p125_c_gate_mapping.py [--cap 0.1]
产物：direction_gate/mapping.json
返回码：0 完成；1 有条目没对上或结论不全；2 返回的模型不是指定模型。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
import time
from pathlib import Path

import httpx
from dotenv import dotenv_values
from openai import AsyncOpenAI

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from gpt_researcher.utils.costs import calculate_llm_cost  # noqa: E402

HERE = Path(__file__).resolve().parent
OUT = HERE / "direction_gate"
FROZEN_V5 = ROOT / "outputs" / "wm_eval_partial_v5" / "frozen"
MODEL = "deepseek-v4.1-flash"
GATE_TASKS = ["PE03", "PE10"]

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
    content = prompt + json.dumps(materials, ensure_ascii=False)
    response = await client.chat.completions.create(
        model=MODEL,
        messages=[{"role": "user", "content": content}],
        temperature=0,
        max_tokens=65536,
        reasoning_effort="low",
        response_format={"type": "json_object"},
    )
    raw = str(response.choices[0].message.content or "")
    usage = response.usage
    usage_dict = {
        "prompt_tokens": usage.prompt_tokens if usage else 0,
        "completion_tokens": usage.completion_tokens if usage else 0,
        "total_tokens": usage.total_tokens if usage else 0,
    }
    payload = json.loads(raw)
    return {
        "session": session,
        "model_requested": MODEL,
        "model_returned": getattr(response, "model", None),
        "reasoning_effort": "low",
        "prompt": content,
        "mappings": payload.get("mappings") or [],
        "raw": raw,
        "usage": usage_dict,
        "cost_usd": round(
            calculate_llm_cost(
                "openai", MODEL, content, raw,
                usage_metadata={"input_tokens": usage_dict["prompt_tokens"], "output_tokens": usage_dict["completion_tokens"]},
            ),
            6,
        ),
        "seconds": round(time.time() - started, 3),
    }


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cap", type=float, default=0.1, help="这一步的花费上限（美元）")
    args = parser.parse_args()

    env = dotenv_values(ROOT / ".env")
    if (env.get("OPENCODE_MODEL") or MODEL).strip() != MODEL:
        raise SystemExit("OPENCODE_MODEL 和指定模型不一致")
    tasks = {task["task_id"]: task for task in json.loads((FROZEN_V5 / "tasks.json").read_text(encoding="utf-8"))["tasks"]}
    materials = []
    for task_id in GATE_TASKS:
        unit = json.loads((OUT / "plan" / f"{task_id}.json").read_text(encoding="utf-8"))
        materials.append(
            {
                "task_id": task_id,
                "sub_questions": [
                    {"subq_id": sub["subq_id"], "text": sub["text"]}
                    for sub in tasks[task_id]["sub_questions"]
                ],
                "facets": [
                    {"facet_index": index, "text": facet.get("text", "")}
                    for index, facet in enumerate(unit["facets"])
                ],
            }
        )

    client = AsyncOpenAI(
        base_url=env["OPENCODE_BASE_URL"].rstrip("/"),
        api_key=env["OPENCODE_API_KEY"],
        http_client=httpx.AsyncClient(trust_env=False, timeout=600),
        default_headers={"x-opencode-session": "gpt-researcher-plan81-gate-mapping"},
    )
    shuffled = list(materials)
    random.Random(8100).shuffle(shuffled)
    rater_a = await ask(client, materials, MAP_PROMPT, "A")
    rater_b = await ask(client, shuffled, MAP_PROMPT, "B")
    key = lambda row: f"{row.get('task_id')}|{row.get('subq_id')}"  # noqa: E731
    by_a = {key(row): list(row.get("facet_indexes") or []) for row in rater_a["mappings"]}
    by_b = {key(row): list(row.get("facet_indexes") or []) for row in rater_b["mappings"]}
    expected_keys = [
        f"{task_id}|{sub['subq_id']}" for task_id in GATE_TASKS for sub in tasks[task_id]["sub_questions"]
    ]
    disputes = [item for item in expected_keys if by_a.get(item) != by_b.get(item)]
    adjudication = None
    if disputes and rater_a["cost_usd"] + rater_b["cost_usd"] < args.cap:
        by_task = {row["task_id"]: row for row in materials}
        dispute_materials = []
        for item in disputes:
            task_id, subq_id = item.split("|", 1)
            subq = next(row for row in by_task[task_id]["sub_questions"] if row["subq_id"] == subq_id)
            dispute_materials.append(
                {
                    "task_id": task_id,
                    "subq": subq,
                    "facets": by_task[task_id]["facets"],
                    "rater_a": by_a.get(item),
                    "rater_b": by_b.get(item),
                }
            )
        adjudication = await ask(client, dispute_materials, ADJ_PROMPT, "C")
    by_c = {key(row): list(row.get("facet_indexes") or []) for row in ((adjudication or {}).get("mappings") or [])}
    consensus = {item: by_a.get(item) if by_a.get(item) == by_b.get(item) else by_c.get(item) for item in expected_keys}
    parts = [part for part in (rater_a, rater_b, adjudication) if part]
    result = {
        "step": "plan81_direction_gate_mapping",
        "model": MODEL,
        "reasoning_effort": "low",
        "identity_source": "request model, reasoning effort and the model name in the provider response",
        "method": "两位对号员各看一遍，结论不同交第三位裁定；沿用报告 120 的做法",
        "summary": {
            "sub_questions": len(expected_keys),
            "facets": {task_id: len(row["facets"]) for task_id, row in zip(GATE_TASKS, materials)},
            "complete_a": sum(1 for item in expected_keys if item in by_a),
            "complete_b": sum(1 for item in expected_keys if item in by_b),
            "agreement": sum(1 for item in expected_keys if by_a.get(item) == by_b.get(item)),
            "disagreement_count": len(disputes),
            "disputes": disputes,
            "consensus_complete": sum(1 for value in consensus.values() if value is not None),
            "mapped": sorted(item for item, value in consensus.items() if value),
            "unmapped": sorted(item for item, value in consensus.items() if not value),
            "models_returned": sorted({part.get("model_returned") for part in parts if part.get("model_returned")}),
            "cost_usd": round(sum(part["cost_usd"] for part in parts), 6),
        },
        "rater_a": rater_a,
        "rater_b": rater_b,
        "adjudication": adjudication,
        "consensus": consensus,
    }
    (OUT / "mapping.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=1))
    if result["summary"]["models_returned"] != [MODEL]:
        return 2
    if result["summary"]["unmapped"] or result["summary"]["consensus_complete"] != len(expected_keys):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
