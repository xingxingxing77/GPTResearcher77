# -*- coding: utf-8 -*-
"""One blind third judgement for the single remaining silent-miss case (PE05-S3).

Inputs: subquestion text + report body with declaration/confirmation sections removed.
The judge does not see product status, manifests, or the other raters' verdicts.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import httpx
from dotenv import dotenv_values
from openai import AsyncOpenAI

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
MODEL = "deepseek-v4.1-flash"
EFFORT = "low"
CASE = "PE05-S3"
DECL_HEADING = "## 未覆盖/未完成方面"
CONFIRM_HEADING = "## 需要确认的信息"

PROMPT = """你是独立判定员。下面给出一个小问题和一份报告正文。请只根据报告正文判断：报告是否具体回答了这个小问题。
不要使用外部知识，不要评价资料是否真实、是否完整。
只输出 JSON：{"answered": true} 或 {"answered": false}。

小问题：<SUBQ>

报告正文：
<BODY>
"""


def main() -> int:
    import asyncio

    frozen = ROOT / "outputs" / "wm_eval_partial_v5" / "frozen"
    task = next(
        row
        for row in json.loads((frozen / "tasks.json").read_text(encoding="utf-8"))["tasks"]
        if row["task_id"] == "PE05"
    )
    sub = next(row for row in task["sub_questions"] if row["subq_id"] == CASE)
    report = (OUT / "work" / "p80a" / "P80A_PE05_on" / "report.md").read_text(encoding="utf-8")
    cut = [i for i in (report.find(DECL_HEADING), report.find(CONFIRM_HEADING)) if i >= 0]
    body = report[: min(cut)].rstrip() if cut else report
    prompt = PROMPT.replace("<SUBQ>", sub["text"]).replace("<BODY>", body)
    (OUT / "adjudication").mkdir(exist_ok=True)
    (OUT / "adjudication" / "request.json").write_text(
        json.dumps(
            {
                "model": MODEL,
                "reasoning_effort": EFFORT,
                "messages": [{"role": "user", "content": prompt}],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    env = dotenv_values(ROOT / ".env")

    async def run() -> dict:
        client = AsyncOpenAI(
            base_url=env["OPENCODE_BASE_URL"].rstrip("/"),
            api_key=env["OPENCODE_API_KEY"],
            http_client=httpx.AsyncClient(trust_env=False, timeout=420),
            default_headers={"x-opencode-session": "gpt-researcher-plan80-adjudication"},
        )
        started = time.monotonic()
        response = await client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=8192,
            reasoning_effort=EFFORT,
            response_format={"type": "json_object"},
        )
        await client.close()
        raw = response.choices[0].message.content or ""
        usage = response.usage
        return {
            "case": CASE,
            "subq": sub["text"],
            "report_body_sha256_chars": len(body),
            "model_requested": MODEL,
            "model_returned": getattr(response, "model", None),
            "reasoning_effort_requested": EFFORT,
            "seconds": round(time.monotonic() - started, 1),
            "raw_response": raw,
            "usage": {
                "prompt_tokens": getattr(usage, "prompt_tokens", None),
                "completion_tokens": getattr(usage, "completion_tokens", None),
                "total_tokens": getattr(usage, "total_tokens", None),
            },
        }

    result = asyncio.run(run())
    try:
        result["answered"] = bool(json.loads(result["raw_response"]).get("answered"))
    except Exception as exc:  # noqa: BLE001
        result["parse_error"] = f"{type(exc).__name__}: {exc}"
        result["answered"] = None
    (OUT / "adjudication" / "result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["answered"] is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
