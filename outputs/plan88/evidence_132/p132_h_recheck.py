# -*- coding: utf-8 -*-
"""plan/88 第 6 节：只重跑答案核对层（12 次调用），复验未确认条数是否复现。"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from gpt_researcher.stages import writer as writer_mod  # noqa: E402

HERE = Path(__file__).resolve().parent
WORK = HERE / "work" / "p81_v5r2_after88"
PREFIX = "P81V5R2AFTER88"
TASKS = [f"PE{i:02d}" for i in range(1, 13)]
HEADINGS = ("## 未覆盖/未完成方面", "## 资料未提供", "## 需要确认的信息")
load_dotenv(ROOT / ".env")


def report_body(text: str) -> str:
    cuts = [text.find(h) for h in HEADINGS if text.find(h) >= 0]
    cut = min(cuts) if cuts else -1
    return (text[:cut] if cut >= 0 else text).rstrip()


def llm_call_factory():
    base = (os.environ.get("OPENCODE_BASE_URL") or "").strip().rstrip("/")
    key = (os.environ.get("OPENCODE_API_KEY") or "").strip()
    model = (os.environ.get("OPENCODE_MODEL") or "deepseek-v4.1-flash").strip()

    async def call(prompt: str) -> str:
        async with httpx.AsyncClient(timeout=600, trust_env=False) as client:
            response = await client.post(
                base + "/chat/completions",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                         "x-opencode-session": "gpt-researcher-plan88-recheck"},
                json={"model": model, "messages": [{"role": "user", "content": prompt}],
                      "temperature": 0.2, "max_tokens": 65536},
            )
        response.raise_for_status()
        return str(response.json()["choices"][0]["message"].get("content") or "")

    return call


async def main_async() -> int:
    call = llm_call_factory()
    sem = asyncio.Semaphore(3)
    rows = []

    async def one(task: str) -> dict:
        unit = WORK / f"{PREFIX}_{task}_on"
        meta = json.loads((unit / "meta.json").read_text(encoding="utf-8"))
        facets = [str(f.get("text") or "") for f in (meta.get("task_state") or {}).get("facets") or []]
        body = report_body((unit / "report.md").read_text(encoding="utf-8"))
        async with sem:
            statuses, out = await writer_mod.check_answer_coverage_llm(meta["query"], facets, body, call)
        if statuses is None:
            return {"task": task, "aborted": True, "error": out.get("error")}
        unknown = [i for i, s in enumerate(statuses) if s == "unknown"]
        return {"task": task, "aborted": False, "unknown": len(unknown),
                "unknown_indexes": unknown, "slot_errors": out.get("slot_errors"),
                "seconds": out.get("seconds")}

    for task in TASKS:
        row = await one(task)
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    result = {
        "units": len(rows),
        "aborted": [r["task"] for r in rows if r.get("aborted")],
        "unknown_total": sum(r.get("unknown", 0) for r in rows),
        "unknown_units": {r["task"]: r["unknown_indexes"] for r in rows if r.get("unknown")},
        "rows": rows,
    }
    (HERE / "recheck_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main_async()))
