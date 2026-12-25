# -*- coding: utf-8 -*-
"""plan/81 旧卷回归：第五版卷 12 篇报告的两位独立盲评（判断每条标准小问答没答）。

做法沿用报告 120 的 p150_g_pipeline_evaluators_p80.py：直接请指定模型
deepseek-v4.1-flash（思考强度 low）；两位互不通气的评分员各看一遍（材料顺序不同，
每批 4 个任务），结论不同的条目交第三位裁定；提示词、原始返回、返回的模型名、
token 用量和估算花费都存档。评分员只看报告正文（去掉声明小节），不看产品状态、
不看资料袋、不看拆出的小问。

终端只打印条数、题号和花费，不打印小问文字。

用法：
    .venv/Scripts/python.exe p125_j_evaluators_v5.py
产物：pipeline_eval/p81_v5/evaluator_results.json
返回码：0 完成；1 有结论不全；2 返回的模型不是指定模型。
"""
from __future__ import annotations

import asyncio
import json
import random
import re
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
FROZEN_V5 = ROOT / "outputs" / "wm_eval_partial_v5" / "frozen"
WORK = HERE / "work" / "p81_v5"
OUT = HERE / "pipeline_eval" / "p81_v5"
MODEL = "deepseek-v4.1-flash"
TASKS = [f"PE{i:02d}" for i in range(1, 13)]
DECL_RE = re.compile(r"\n##\s*(?:未覆盖/未完成方面|需要确认的信息)", re.S)

RATER_PROMPT = """你是独立盲评员。下面每条材料包含 task_id、若干 sub_questions，以及 report_body。
report_body 已去掉声明小节。请只根据 report_body 判断每个子问题是否得到具体回答。
不要使用外部知识，不要看产品状态，不要评价资料是否真实。
如果报告明确说“没有资料/无法核实”，该子问题 answered=false；只给计划、预计、阶段综述或侧面信息，也不能算具体回答。
只输出 JSON：{"ratings":[{"task_id":"PD01","subq_id":"PD01-S1","answered":true}]}。
所有输入子问题都必须逐条给出 true 或 false。
材料："""

ADJ_PROMPT = """你是第三位最终裁定者。你看不到产品状态，只看争议材料、甲和乙的判断。
请只根据 report_body 是否具体回答 subq 做最后判断。
只输出 JSON：{"ratings":[{"task_id":"...","subq_id":"...","answered":true}]}。
争议材料："""


def report_body(text: str) -> str:
    match = DECL_RE.search(text or "")
    return (text[:match.start()] if match else text or "").rstrip()


def chunks(items: list[dict], size: int = 4) -> list[list[dict]]:
    return [items[i : i + size] for i in range(0, len(items), size)]


async def rate(client: AsyncOpenAI, materials: list[dict], session: str, prompt: str) -> dict:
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
    payload = json.loads(raw)
    usage = response.usage
    usage_dict = {
        "prompt_tokens": usage.prompt_tokens if usage else 0,
        "completion_tokens": usage.completion_tokens if usage else 0,
        "total_tokens": usage.total_tokens if usage else 0,
    }
    return {
        "session": session,
        "prompt": content,
        "raw": raw,
        "model_requested": MODEL,
        "model_returned": getattr(response, "model", None),
        "reasoning_effort": "low",
        "ratings": payload.get("ratings") or [],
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


async def rate_all_chunks(client: AsyncOpenAI, materials: list[dict], session: str, prompt: str) -> dict:
    parts = []
    for index, batch in enumerate(chunks(materials), start=1):
        result = await rate(client, batch, f"{session}{index}", prompt)
        parts.append(result)
        print(json.dumps({"session": f"{session}{index}", "ratings": len(result["ratings"]), "cost_usd": result["cost_usd"]}, ensure_ascii=False), flush=True)
    usage = {key: sum(part["usage"][key] for part in parts) for key in ("prompt_tokens", "completion_tokens", "total_tokens")}
    return {
        "session": session,
        "parts": parts,
        "ratings": [rating for part in parts for rating in part["ratings"]],
        "usage": usage,
        "cost_usd": round(sum(part["cost_usd"] for part in parts), 6),
        "seconds": round(sum(part["seconds"] for part in parts), 3),
        "models_returned": sorted({part["model_returned"] for part in parts if part.get("model_returned")}),
    }


async def main() -> None:
    env = dotenv_values(ROOT / ".env")
    if (env.get("OPENCODE_MODEL") or MODEL).strip() != MODEL:
        raise SystemExit("OPENCODE_MODEL mismatch")
    tasks = json.loads((FROZEN_V5 / "tasks.json").read_text(encoding="utf-8"))["tasks"]
    materials = []
    for task in tasks:
        report = (WORK / f"P81V5_{task['task_id']}_on" / "report.md").read_text(encoding="utf-8")
        materials.append(
            {
                "task_id": task["task_id"],
                "sub_questions": [{"subq_id": sub["subq_id"], "text": sub["text"]} for sub in task["sub_questions"]],
                "report_body": report_body(report),
            }
        )

    shuffled = list(materials)
    random.Random(8102).shuffle(shuffled)
    client = AsyncOpenAI(
        base_url=env["OPENCODE_BASE_URL"].rstrip("/"),
        api_key=env["OPENCODE_API_KEY"],
        http_client=httpx.AsyncClient(trust_env=False, timeout=900),
        default_headers={"x-opencode-session": "gpt-researcher-plan81-v5-evaluators"},
    )
    rater_a = await rate_all_chunks(client, materials, "A", RATER_PROMPT)
    rater_b = await rate_all_chunks(client, shuffled, "B", RATER_PROMPT)
    key = lambda row: (row.get("task_id"), row.get("subq_id"))  # noqa: E731
    by_a = {key(row): row.get("answered") for row in rater_a["ratings"]}
    by_b = {key(row): row.get("answered") for row in rater_b["ratings"]}
    expected_keys = [(task["task_id"], sub["subq_id"]) for task in tasks for sub in task["sub_questions"]]
    disputes = [item for item in expected_keys if by_a.get(item) != by_b.get(item)]
    adjudication = None
    if disputes:
        by_task = {task["task_id"]: task for task in tasks}
        disputed = []
        for task_id, subq_id in disputes:
            material = next(row for row in materials if row["task_id"] == task_id)
            subq = next(sub for sub in by_task[task_id]["sub_questions"] if sub["subq_id"] == subq_id)
            disputed.append(
                {
                    "task_id": task_id,
                    "subq_id": subq_id,
                    "subq_text": subq["text"],
                    "report_body": material["report_body"],
                    "rater_a": by_a.get((task_id, subq_id)),
                    "rater_b": by_b.get((task_id, subq_id)),
                }
            )
        adjudication = await rate_all_chunks(client, disputed, "C", ADJ_PROMPT)
    by_c = {key(row): row.get("answered") for row in ((adjudication or {}).get("ratings") or [])}
    consensus = {}
    for item in expected_keys:
        consensus[f"{item[0]}|{item[1]}"] = by_a.get(item) if by_a.get(item) == by_b.get(item) else by_c.get(item)
    parts = [part for part in (rater_a, rater_b, adjudication) if part]
    result = {
        "step": "plan81_v5_blind_ratings",
        "model": MODEL,
        "reasoning_effort": "low",
        "identity_source": "request model, reasoning effort and the model name in the provider response",
        "method": "两位互不通气的评分员，材料顺序不同；结论不同交第三位裁定",
        "summary": {
            "sub_questions": len(expected_keys),
            "rater_a_complete": sum(1 for item in expected_keys if by_a.get(item) is not None),
            "rater_b_complete": sum(1 for item in expected_keys if by_b.get(item) is not None),
            "agreement": sum(1 for item in expected_keys if by_a.get(item) == by_b.get(item)),
            "disagreement_count": len(disputes),
            "disputes": ["|".join(item) for item in disputes],
            "consensus_complete": sum(1 for value in consensus.values() if value is not None),
            "models_returned": sorted({model for part in parts for model in part["models_returned"]}),
            "cost_usd": round(sum(part["cost_usd"] for part in parts), 6),
        },
        "rater_a": rater_a,
        "rater_b": rater_b,
        "adjudication": adjudication,
        "consensus": consensus,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "evaluator_results.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=1))
    if result["summary"]["models_returned"] != [MODEL]:
        raise SystemExit(2)
    if result["summary"]["consensus_complete"] != len(expected_keys):
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
