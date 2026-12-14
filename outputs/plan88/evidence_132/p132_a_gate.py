# -*- coding: utf-8 -*-
"""plan/88 方向门：12 篇存档报告重跑核对，按事实级声明渲染并检查完整性。

不重跑研究；只重跑答案核对（12 次模型调用），所有结论只记计数和编号。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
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
WORK = ROOT / "outputs" / "plan86" / "evidence_130" / "work" / "p81_v5r2_after"
PREFIX = "P81V5R2AFTER"
TASKS = [f"PE{i:02d}" for i in range(1, 13)]
HEADINGS = (rc.DECLARATION_HEADING, rc.ABSENCE_HEADING, rc.CONFIRMATION_HEADING)
load_dotenv(ROOT / ".env")


def report_body(text: str) -> str:
    cuts = [text.find(f"## {heading}") for heading in HEADINGS if text.find(f"## {heading}") >= 0]
    cut = min(cuts) if cuts else -1
    return (text[:cut] if cut >= 0 else text).rstrip()


def make_llm_call() -> callable:
    base = (os.environ.get("OPENCODE_BASE_URL") or "").strip().rstrip("/")
    key = (os.environ.get("OPENCODE_API_KEY") or "").strip()
    model = (os.environ.get("OPENCODE_MODEL") or "deepseek-v4.1-flash").strip()

    async def llm_call(prompt: str) -> str:
        async with httpx.AsyncClient(timeout=600, trust_env=False) as client:
            response = await client.post(
                base + "/chat/completions",
                headers={
                    "Authorization": f"Bearer {key}",
                    "Content-Type": "application/json",
                    "x-opencode-session": "gpt-researcher-plan88-gate",
                },
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.2,
                    "max_tokens": 65536,
                },
            )
        response.raise_for_status()
        return str(response.json()["choices"][0]["message"].get("content") or "")

    return llm_call


def section_map(declaration: str) -> dict[str, list[str]]:
    result = {name: [] for name in HEADINGS}
    current = None
    for line in declaration.splitlines():
        stripped = line.strip()
        for name in HEADINGS:
            if stripped == f"## {name}":
                current = name
                break
        else:
            if current and stripped.startswith("- "):
                result[current].append(stripped)
    return result


def facet_lines(lines: list[str], facet_text: str) -> list[str]:
    prefix = f"- {facet_text}："
    return [line for line in lines if line.startswith(prefix)]


def normalized(text: str) -> str:
    return writer_mod._normalize_quote_text(text or "")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(HERE / "gate_result.json"))
    args = parser.parse_args()
    llm_call = make_llm_call()
    semaphore = asyncio.Semaphore(3)
    records = []
    failures = []

    async def one(task: str) -> dict:
        unit = WORK / f"{PREFIX}_{task}_on"
        meta = json.loads((unit / "meta.json").read_text(encoding="utf-8"))
        facet_texts = [str(f.get("text") or "") for f in (meta.get("task_state") or {}).get("facets") or []]
        body = report_body((unit / "report.md").read_text(encoding="utf-8"))
        query = meta["query"]
        async with semaphore:
            statuses, meta_out = await writer_mod.check_answer_coverage_llm(query, facet_texts, body, llm_call)
        if statuses is None:
            return {"task": task, "aborted": True, "error": meta_out.get("error")}
        slots = meta_out.get("slots") or [[] for _ in statuses]
        errors = meta_out.get("slot_errors") or ["" for _ in statuses]
        uncovered = meta_out.get("uncovered_segments") or [[] for _ in statuses]
        quotes = meta_out.get("quotes") or ["" for _ in statuses]

        ctx = ResearchContext(core_query=query)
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
            }
            for i in range(len(statuses))
        ])
        ctx.record_answer_coverage_meta(source="llm", measured=True, seconds=meta_out.get("seconds", 0.0), error="")
        declaration = ctx.coverage_declaration()
        sections = section_map(declaration)
        task_failures = []
        gap_checked = absence_checked = confirm_checked = honest_checked = 0
        for facet in ctx.state.facets:
            facet_text = facet.text
            lines = facet_lines(sections[rc.DECLARATION_HEADING], facet_text)
            anchor_ok = bool(lines)
            fact_labels = []
            if getattr(facet, "facts_source", "") == "valid":
                gap_labels = ctx._fact_labels(facet, ("unmet", "unknown"))
                absence_pairs = []
                confirm_labels = []
                for slot in facet.slots:
                    if slot.get("state") == "met" and slot.get("kind") == "absence":
                        if len(absence_pairs) < 2:
                            absence_pairs.append(ctx._fact_label(facet, slot))
                    if (
                        slot.get("state") == "met"
                        and slot.get("kind") == "existence"
                        and slot.get("confirmation_required") is True
                    ):
                        confirm_labels.append(ctx._fact_label(facet, slot))
                fact_labels = gap_labels + absence_pairs + confirm_labels
                if gap_labels:
                    gap_checked += 1
                    if not lines or not all(label in lines[0] for label in gap_labels):
                        task_failures.append({"facet_index": facet.facet_id - 1, "reason": "gap_labels_missing"})
                if absence_pairs:
                    absence_checked += 1
                    absence_lines = facet_lines(sections[rc.ABSENCE_HEADING], facet_text)
                    if not absence_lines or not all(label in absence_lines[0] for label in absence_pairs):
                        task_failures.append({"facet_index": facet.facet_id - 1, "reason": "absence_labels_missing"})
                if confirm_labels:
                    confirm_checked += 1
                    confirm_lines = facet_lines(sections[rc.CONFIRMATION_HEADING], facet_text)
                    if not confirm_lines or not all(label in confirm_lines[0] for label in confirm_labels):
                        task_failures.append({"facet_index": facet.facet_id - 1, "reason": "confirm_labels_missing"})
            elif facet.answer_status == "unknown":
                honest_checked += 1
                unknown_line = f"- {facet_text}：未能确认报告是否回答"
                if unknown_line not in sections[rc.DECLARATION_HEADING]:
                    task_failures.append({"facet_index": facet.facet_id - 1, "reason": "unknown_not_declared"})
            for label in fact_labels:
                if label and normalized(label) not in normalized(facet_text):
                    task_failures.append({"facet_index": facet.facet_id - 1, "reason": "label_out_of_facet"})
        for failure in task_failures:
            failure["task"] = task
        failures.extend(task_failures)
        return {
            "task": task,
            "aborted": False,
            "facets": len(facet_texts),
            "facts": ctx.fact_counts,
            "fact_coverage": ctx.fact_coverage,
            "gap_checked": gap_checked,
            "absence_checked": absence_checked,
            "confirm_checked": confirm_checked,
            "honest_checked": honest_checked,
            "failures": len(task_failures),
            "seconds": meta_out.get("seconds"),
        }

    started = time.time()
    for task in TASKS:
        record = asyncio.run(one(task))
        records.append(record)
        print(json.dumps(record, ensure_ascii=False), flush=True)

    result = {
        "subjects": len(TASKS),
        "aborted": [r["task"] for r in records if r.get("aborted")],
        "failures": failures,
        "checks": {
            "facts_total": sum((r.get("facts") or {}).get("total", 0) for r in records if not r.get("aborted")),
            "facts_met": sum((r.get("facts") or {}).get("met", 0) for r in records if not r.get("aborted")),
            "facets_without_facts": sum((r.get("facts") or {}).get("facets_without_facts", 0) for r in records if not r.get("aborted")),
            "gap_checked": sum(r.get("gap_checked", 0) for r in records if not r.get("aborted")),
            "absence_checked": sum(r.get("absence_checked", 0) for r in records if not r.get("aborted")),
            "confirm_checked": sum(r.get("confirm_checked", 0) for r in records if not r.get("aborted")),
            "honest_checked": sum(r.get("honest_checked", 0) for r in records if not r.get("aborted")),
            "seconds": round(time.time() - started, 1),
        },
        "pass": not failures and not any(r.get("aborted") for r in records),
    }
    Path(args.out).write_text(json.dumps({"records": records, **result}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "records"}, ensure_ascii=False, indent=1))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
