# -*- coding: utf-8 -*-
"""Two independent blind raters for one v5 pipeline pass."""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import re
import time
from pathlib import Path

import httpx
from dotenv import dotenv_values
from openai import AsyncOpenAI


ROOT = Path(__file__).resolve().parents[3]
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5" / "frozen"
BASE = ROOT / "outputs" / "plan80" / "evidence_123"
WORK = BASE / "work"
OUT = BASE / "pipeline_eval"
MODEL = "deepseek-v4.1-flash"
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
    return [items[i:i + size] for i in range(0, len(items), size)]


async def rate(client: AsyncOpenAI, materials: list[dict], session: str, prompt: str) -> dict:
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
        "raw": raw,
        "model_returned": getattr(response, "model", None),
        "ratings": payload.get("ratings") or [],
        "usage": {
            "prompt_tokens": response.usage.prompt_tokens if response.usage else 0,
            "completion_tokens": response.usage.completion_tokens if response.usage else 0,
            "total_tokens": response.usage.total_tokens if response.usage else 0,
        },
        "seconds": round(time.time() - started, 3),
    }


async def rate_all_chunks(client: AsyncOpenAI, materials: list[dict], session: str, prompt: str) -> dict:
    batches = chunks(materials)
    parts = []
    for index, batch in enumerate(batches, start=1):
        result = await rate(client, batch, f"{session}{index}", prompt)
        parts.append(result)
    usage = {
        key: sum(part["usage"][key] for part in parts)
        for key in ("prompt_tokens", "completion_tokens", "total_tokens")
    }
    return {
        "session": session,
        "parts": parts,
        "ratings": [rating for part in parts for rating in part["ratings"]],
        "usage": usage,
        "seconds": round(sum(part["seconds"] for part in parts), 3),
        "models_returned": sorted(
            {part["model_returned"] for part in parts if part.get("model_returned")}
        ),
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
        report = (WORK / out_root / unit / "report.md").read_text(encoding="utf-8")
        materials.append(
            {
                "task_id": task["task_id"],
                "sub_questions": [
                    {"subq_id": sub["subq_id"], "text": sub["text"]}
                    for sub in task["sub_questions"]
                ],
                "report_body": report_body(report),
            }
        )

    shuffled = list(materials)
    random.Random(7800 + args.pass_no).shuffle(shuffled)
    client = AsyncOpenAI(
        base_url=env["OPENCODE_BASE_URL"].rstrip("/"),
        api_key=env["OPENCODE_API_KEY"],
        http_client=httpx.AsyncClient(trust_env=False, timeout=900),
        default_headers={"x-opencode-session": f"gpt-researcher-plan80-pipeline"},
    )
    rater_a = await rate_all_chunks(client, materials, "A", RATER_PROMPT)
    rater_b = await rate_all_chunks(client, shuffled, "B", RATER_PROMPT)
    key = lambda row: (row.get("task_id"), row.get("subq_id"))
    by_a = {key(row): row.get("answered") for row in rater_a["ratings"]}
    by_b = {key(row): row.get("answered") for row in rater_b["ratings"]}
    expected_keys = [(task["task_id"], sub["subq_id"]) for task in tasks for sub in task["sub_questions"]]
    disputes = [item for item in expected_keys if by_a.get(item) != by_b.get(item)]
    adjudication = None
    if disputes:
        by_task = {task["task_id"]: task for task in tasks}
        disputed_materials = []
        for task_id, subq_id in disputes:
            material = next(row for row in materials if row["task_id"] == task_id)
            subq = next(sub for sub in by_task[task_id]["sub_questions"] if sub["subq_id"] == subq_id)
            disputed_materials.append(
                {
                    "task_id": task_id,
                    "subq_id": subq_id,
                    "subq_text": subq["text"],
                    "report_body": material["report_body"],
                    "rater_a": by_a.get((task_id, subq_id)),
                    "rater_b": by_b.get((task_id, subq_id)),
                }
            )
        adjudication = await rate_all_chunks(client, disputed_materials, "C", ADJ_PROMPT)
    by_c = {key(row): row.get("answered") for row in ((adjudication or {}).get("ratings") or [])}
    consensus = {}
    for item in expected_keys:
        consensus[f"{item[0]}|{item[1]}"] = (
            by_a.get(item) if by_a.get(item) == by_b.get(item) else by_c.get(item)
        )
    result = {
        "model": MODEL,
        "reasoning_effort": "low",
        "identity_source": "provider response metadata",
        "pass": args.pass_no,
        "summary": {
            "sub_questions": len(expected_keys),
            "rater_a_complete": sum(1 for item in expected_keys if by_a.get(item) is not None),
            "rater_b_complete": sum(1 for item in expected_keys if by_b.get(item) is not None),
            "agreement": sum(1 for item in expected_keys if by_a.get(item) == by_b.get(item)),
            "disagreement_count": len(disputes),
            "disputes": ["|".join(item) for item in disputes],
            "consensus_complete": sum(1 for value in consensus.values() if value is not None),
            "models_returned": sorted(set(rater_a["models_returned"] + rater_b["models_returned"])),
        },
        "rater_a": rater_a,
        "rater_b": rater_b,
        "adjudication": adjudication,
        "consensus": consensus,
    }
    target = OUT / "p80a"
    target.mkdir(parents=True, exist_ok=True)
    (target / "evaluator_results.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(json.dumps(result["summary"], ensure_ascii=False, indent=1))
    if result["summary"]["consensus_complete"] != len(expected_keys):
        raise SystemExit(1)
    if result["summary"]["models_returned"] != [MODEL]:
        raise SystemExit(2)


if __name__ == "__main__":
    asyncio.run(main())
