# -*- coding: utf-8 -*-
"""plan/90 第二版方向门：12 篇存档报告重跑“主核对 + 专用资料缺口抽取”，检查事项点名。

每个单元 2 次模型调用（主核对 + 专用抽取）；不重跑研究、不重写报告。
只输出计数和编号；完整声明存进 gate_result_v2.json 备查。
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from gpt_researcher.context import research_context as rc  # noqa: E402
from gpt_researcher.context.model import FacetStatus  # noqa: E402
from gpt_researcher.context.research_context import ResearchContext  # noqa: E402
from gpt_researcher.stages import writer as writer_mod  # noqa: E402

HERE = Path(__file__).resolve().parent
WORK = ROOT / "outputs" / "plan88" / "evidence_132" / "work" / "p81_v5r2_after88"
PREFIX = "P81V5R2AFTER88"
TASKS = [f"PE{i:02d}" for i in range(1, 13)]
HEADINGS = (rc.DECLARATION_HEADING, rc.ABSENCE_HEADING, rc.CONFIRMATION_HEADING)
load_dotenv(ROOT / ".env")


def report_body(text: str) -> str:
    cuts = [text.find(f"## {heading}") for heading in HEADINGS if text.find(f"## {heading}") >= 0]
    cut = min(cuts) if cuts else -1
    return (text[:cut] if cut >= 0 else text).rstrip()


def make_llm_call():
    base = (os.environ.get("OPENCODE_BASE_URL") or "").strip().rstrip("/")
    key = (os.environ.get("OPENCODE_API_KEY") or "").strip()
    model = (os.environ.get("OPENCODE_MODEL") or "deepseek-v4.1-flash").strip()

    async def call(prompt: str) -> str:
        async with httpx.AsyncClient(timeout=600, trust_env=False) as client:
            response = await client.post(
                base + "/chat/completions",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                         "x-opencode-session": "gpt-researcher-plan90-gate-v2"},
                json={"model": model, "messages": [{"role": "user", "content": prompt}],
                      "temperature": 0.2, "max_tokens": 65536},
            )
        response.raise_for_status()
        return str(response.json()["choices"][0]["message"].get("content") or "")

    return call


def absence_lines(declaration: str) -> list[str]:
    marker = f"## {rc.ABSENCE_HEADING}"
    if marker not in declaration:
        return []
    block = declaration.split(marker, 1)[1]
    end = f"## {rc.CONFIRMATION_HEADING}"
    if end in block:
        block = block.split(end, 1)[0]
    return [line.strip() for line in block.splitlines() if line.strip().startswith("- ")]


def norm(text: str) -> str:
    return writer_mod._normalize_quote_text(text or "")


async def main_async() -> int:
    call = make_llm_call()
    sem = asyncio.Semaphore(3)
    records = []
    failures = []
    samples = []

    async def one(task: str) -> dict:
        unit = WORK / f"{PREFIX}_{task}_on"
        meta = json.loads((unit / "meta.json").read_text(encoding="utf-8"))
        facet_texts = [str(f.get("text") or "") for f in (meta.get("task_state") or {}).get("facets") or []]
        body = report_body((unit / "report.md").read_text(encoding="utf-8"))
        async with sem:
            statuses, out = await writer_mod.check_answer_coverage_llm(meta["query"], facet_texts, body, call)
        if statuses is None:
            return {"task": task, "aborted": True, "error": out.get("error")}
        slots = out.get("slots") or [[] for _ in statuses]
        errors = out.get("slot_errors") or ["" for _ in statuses]
        uncovered = out.get("uncovered_segments") or [[] for _ in statuses]
        quotes = out.get("quotes") or ["" for _ in statuses]
        absences = out.get("report_absences") or [[] for _ in statuses]
        absence_source = out.get("report_absence_source", "llm")
        absence_error = out.get("report_absence_error", "")
        ctx = ResearchContext(core_query=meta["query"])
        ctx.set_facets([
            FacetStatus(facet_id=i + 1, text=text, covered_by=[1], status="covered", evidence_status="covered")
            for i, text in enumerate(facet_texts)
        ])
        ctx.record_facet_answers([
            {
                "status": statuses[i],
                "quote": quotes[i] if statuses[i] == "answered" else "",
                "raw": quotes[i],
                "verified_by": "l1" if statuses[i] == "answered" else "",
                "slots": slots[i],
                "slots_valid": not errors[i],
                "uncovered_segments": uncovered[i] if i < len(uncovered) else [],
                "report_absences": absences[i] if i < len(absences) else [],
            }
            for i in range(len(statuses))
        ])
        ctx.record_answer_coverage_meta(source="llm", measured=True, seconds=out.get("seconds", 0.0), error="")
        declaration = ctx.coverage_declaration()
        lines = absence_lines(declaration)
        total = declared = 0
        task_failures = []
        details = []
        if absence_source != "llm":
            task_failures.append({"reason": "absence_extractor_fallback", "error": absence_error})
        for index, facet in enumerate(ctx.state.facets):
            entries = [entry for entry in (getattr(facet, "report_absences", []) or []) if isinstance(entry, dict)]
            if not entries or facet.answer_status != "answered":
                continue
            facet_lines = [line for line in lines if line.startswith(f"- {facet.text}：")]
            facet_norm = norm("\n".join(facet_lines))
            unique = {}
            for entry in entries:
                item = str(entry.get("item") or "").strip()
                quote = str(entry.get("quote") or "").strip()
                if not item or not quote:
                    continue
                unique.setdefault(norm(item), {"item": item, "quotes": []})["quotes"].append(quote)
            for key, payload in unique.items():
                item = payload["item"]
                quotes_list = payload["quotes"]
                total += 1
                details.append({"facet_index": index, "item": item, "quotes": quotes_list})
                if len(samples) < 10:
                    samples.append({"task": task, "item": item, "quote": quotes_list[0]})
                for quote in quotes_list:
                    if key not in norm(quote):
                        task_failures.append({"facet_index": index, "item": item, "reason": "item_not_in_quote"})
                    if norm(quote) not in norm(body):
                        task_failures.append({"facet_index": index, "item": item, "reason": "quote_not_in_report"})
                    if not any(marker in norm(quote) for marker in writer_mod._NEGATIVE_MARKERS):
                        task_failures.append({"facet_index": index, "item": item, "reason": "no_negative_marker"})
                    needle = norm(rc._clean_quote_for_display(quote)).rstrip("。.!！?？；;,")
                    if needle and needle not in facet_norm:
                        task_failures.append({"facet_index": index, "item": item, "reason": "quote_not_printed"})
                if key in facet_norm or key == norm(facet.text):
                    declared += 1
                else:
                    task_failures.append({"facet_index": index, "item": item, "reason": "not_named"})
        for failure in task_failures:
            failure["task"] = task
        failures.extend(task_failures)
        return {
            "task": task,
            "aborted": False,
            "statuses": {s: statuses.count(s) for s in ("answered", "missing", "unknown")},
            "report_absences_total": total,
            "declared": declared,
            "absence_source": absence_source,
            "absence_error": absence_error,
            "failures": len(task_failures),
            "details": details,
            "declaration": declaration,
            "seconds": out.get("seconds"),
            "absence_seconds": out.get("report_absence_seconds"),
        }

    started = time.time()
    for task in TASKS:
        record = await one(task)
        records.append(record)
        summary = {k: v for k, v in record.items() if k not in ("details", "declaration")}
        print(json.dumps(summary, ensure_ascii=False), flush=True)

    total = sum(r.get("report_absences_total", 0) for r in records if not r.get("aborted"))
    result = {
        "mode": "plan90 v2 dedicated extraction",
        "units": len(records),
        "aborted": [r["task"] for r in records if r.get("aborted")],
        "report_absences_total": total,
        "declared": sum(r.get("declared", 0) for r in records if not r.get("aborted")),
        "fallback_units": [r["task"] for r in records if r.get("absence_source") not in (None, "llm")],
        "failures": failures,
        "samples_first_10": samples,
        "records": records,
        "seconds": round(time.time() - started, 1),
        "pass": not failures and not any(r.get("aborted") for r in records) and total > 0,
        "no_items": total == 0,
    }
    (HERE / "gate_result_v2.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k not in ("records", "samples_first_10", "failures")}, ensure_ascii=False, indent=1))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main_async()))
