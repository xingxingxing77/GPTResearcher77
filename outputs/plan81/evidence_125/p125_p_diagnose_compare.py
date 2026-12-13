# -*- coding: utf-8 -*-
"""诊断：比较类方面为什么在 GLM 下被记成“未能确认”（不打印题面或报告原文）。

对指定的几道题，用产品同一份核对逻辑（writer.check_answer_coverage_llm）重放一次：
输入是当时存档的原始任务、产品拆出的方面原文和报告正文；模型用临时 GLM 接口。
只输出每个方面的状态、slot 校验失败原因、slot 条数和摘句长度，不输出任何原文。

用法：
    .venv/Scripts/python.exe p125_p_diagnose_compare.py
产物：compare_unknown_diagnosis.json
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from gpt_researcher.stages import writer as writer_mod  # noqa: E402

HERE = Path(__file__).resolve().parent
WORK = HERE / "work" / "p81_v6_glm"
BASE_URL = "https://open.bigmodel.cn/api/coding/paas/v4"
API_KEY = "8fca362a2e954c75aa859be4d0a8d106.e7M0MK9Cbun9pQWt"
MODEL = "glm-5.3-flash"
TASKS = ["PG01", "PG05", "PG06"]
DECL_HEADINGS = ("## 未覆盖/未完成方面", "## 需要确认的信息")


def report_body(text: str) -> str:
    cut = min([i for i in (text.find(h) for h in DECL_HEADINGS) if i >= 0], default=-1)
    return (text[:cut] if cut >= 0 else text).rstrip()


async def main() -> int:
    records = []
    for tid in TASKS:
        unit = WORK / f"P81V6GLM_{tid}_on"
        meta = json.loads((unit / "meta.json").read_text(encoding="utf-8"))
        facets = [f.get("text", "") for f in (meta.get("task_state") or {}).get("facets") or []]
        query = meta["query"]
        body = report_body((unit / "report.md").read_text(encoding="utf-8"))

        async def llm_call(prompt: str) -> str:
            async with httpx.AsyncClient(timeout=600, trust_env=False) as client:
                response = await client.post(
                    BASE_URL + "/chat/completions",
                    headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
                    json={
                        "model": MODEL,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.2,
                        "max_tokens": 65536,
                    },
                )
            response.raise_for_status()
            return str(response.json()["choices"][0]["message"].get("content") or "")

        started = time.time()
        statuses, meta_out = await writer_mod.check_answer_coverage_llm(query, facets, body, llm_call)
        rows = []
        if statuses is None:
            rows = [{"facet_index": i, "status": "aborted", "error": meta_out.get("error")} for i in range(len(facets))]
        else:
            for i, status in enumerate(statuses):
                slots = (meta_out.get("slots") or [])[i] if i < len(meta_out.get("slots") or []) else []
                rows.append(
                    {
                        "facet_index": i,
                        "status": status,
                        "slot_error": (meta_out.get("slot_errors") or [])[i],
                        "slot_count": len(slots),
                        "met_quote_chars": sum(len(str(s.get("quote") or "")) for s in slots if s.get("state") == "met"),
                    }
                )
        records.append(
            {
                "task_id": tid,
                "seconds": round(time.time() - started, 1),
                "model": MODEL,
                "aborted": statuses is None,
                "facets": rows,
            }
        )
        print(json.dumps({"task_id": tid, "aborted": statuses is None, "facets": rows}, ensure_ascii=False), flush=True)
    (HERE / "compare_unknown_diagnosis.json").write_text(
        json.dumps({"note": "只记录状态和校验原因，不含题面或报告原文", "records": records}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
