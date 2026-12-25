# -*- coding: utf-8 -*-
"""plan/71 第 3 步预检：方面源头修正（方案 B 候选提示词）在旧 24 个单元上的零实体检查。

不重做检索：从存档 meta 里取原始问题与子查询清单，按候选提示词只调一次“拆方面”，
再用 8 卷实体表反查——方面里出现了原始问题没有的实体即记一条命中。

用法：
    .venv/Scripts/python.exe p142_a_facet_source_precheck.py --out outputs/验收证据/plan71/facet_source_precheck.json

判据：命中 0 才允许把候选提示词写进产品；命中 >0 改用两次调用方案或停下报告。
花费：24 次拆分调用，成本回调逐次累计并落盘（不是账单，是估算）。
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

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "outputs" / "评测资产" / "长期情景记忆" / "v4" / "scripts"))

from gpt_researcher.stages.research_conductor import _parse_plan_coverage  # noqa: E402
from gpt_researcher.utils.llm import create_chat_completion  # noqa: E402
from p138_c_check_entities import EXISTING, load_entities  # noqa: E402

# plan/71 §2.1 候选提示词（方案 B）：方面只从原始问题展开、一条只问一件事；
# 子查询只用于覆盖判断。无示例、无实体/年份/指标/题型词。
NEW_PLAN_COVERAGE_PROMPT = """你是研究计划的覆盖检查器。给定原始任务和已生成的子查询，请：
1. 只把原始任务拆成最小必需方面，每个方面写成一句可回答的问题。方面只能来自原始任务的文字和它的直接展开；子查询只用于第 2 步的覆盖判断，不得作为方面内容的来源。方面里不得出现原始任务没有提到的具体事物（具体的项目、产品、业务、事件、地点、机构、数字或专有名称）。每个方面只问一件事；原始任务里有并列的多件事，就拆成多条方面。每个方面必须自包含：读者不看原任务也能知道在问谁/什么；不要强行套某类模板；
2. 判断每条子查询覆盖了哪些方面；
3. 对没有被子查询覆盖的方面，给出最多 2 条补充子查询；不要重复已有子查询；
   每个未覆盖方面都必须落到某条补充子查询上，不要留空。

只输出 JSON，不要解释：
{
  "facets": [{"text": "<方面问题原文>", "keywords": ["<关键词>"]}],
  "coverage": [{"facet_index": 0, "covered_by": [1, 2]}],
  "supplements": [{"facet_indexes": [2], "query": "..."}]
}
facet_index 从 0 开始；covered_by 是子查询编号（从 1 开始）。"""

ROOTS = [
    ROOT / "outputs/评测资产/工作记忆/形状卷/v3/work/p70a",
    ROOT / "outputs/评测资产/工作记忆/形状卷/v3/work/p70a_pass2",
]
TIMEOUT_S = 300
MAX_TOKENS = 65536


def load_env() -> None:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    base = (os.environ.get("OPENCODE_BASE_URL") or "").strip()
    key = (os.environ.get("OPENCODE_API_KEY") or "").strip()
    if base and key:
        os.environ["OPENAI_BASE_URL"] = base.rstrip("/")
        os.environ["OPENAI_API_KEY"] = key


def model_and_kwargs() -> tuple[str, dict]:
    base = (os.environ.get("OPENCODE_BASE_URL") or "").strip()
    key = (os.environ.get("OPENCODE_API_KEY") or "").strip()
    if base and key:
        model = (os.environ.get("OPENCODE_MODEL") or "deepseek-v4.1-flash").strip()
        return model, {"default_headers": {"x-opencode-session": "gpt-researcher-plan71-pre",
                                           "User-Agent": "gpt-researcher/plan71"}}
    return "glm-5.3-flash", {}


def load_units() -> list[dict]:
    units = []
    for root in ROOTS:
        for d in sorted(p for p in root.iterdir() if p.is_dir() and (p / "meta.json").exists()):
            meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
            state = meta.get("task_state") or {}
            query = meta.get("query") or ""
            subqueries = [str(it.get("text") or "") for it in (state.get("items") or []) if it.get("text")]
            facets = [f.get("text", "") for f in (state.get("facets") or [])]
            if not query or not subqueries:
                continue
            units.append({"unit": d.name, "query": query, "subqueries": subqueries, "old_facets": facets})
    return units


def build_prompt(query: str, subqueries: list[str]) -> str:
    return (
        f"{NEW_PLAN_COVERAGE_PROMPT}\n\n原始任务：{query}\n"
        f"已生成子查询（编号从 1 开始）：\n"
        + "\n".join(f"{i + 1}. {q}" for i, q in enumerate(subqueries))
    )


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text or "").lower()


def _entity_parts(ent: str) -> list[str]:
    """组合实体（如“甲与乙”）拆成成分；成分都在问题里时不算新实体。"""
    parts = [p.strip() for p in re.split(r"[与和及、]", ent or "") if p.strip()]
    return parts or [ent]


def entity_hits(facets: list[str], query: str, entities: set[str]) -> list[dict]:
    q = _norm(query)
    hits = []
    for idx, text in enumerate(facets):
        flat = _norm(text)
        for ent in entities:
            key = _norm(ent)
            if len(key) < 2 or key in q or key not in flat:
                continue
            parts = _entity_parts(ent)
            if len(parts) > 1 and all(_norm(p) in q for p in parts):
                continue  # 组合实体，所有成分都在原始问题里 → 不是问题外的新实体
            hits.append({"facet_index": idx, "entity": ent})
    return hits


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--concurrency", type=int, default=2)
    ap.add_argument("--recompute", default=None,
                    help="不调模型，读已存 rows 重算实体命中（修检查器后用）")
    args = ap.parse_args()
    load_env()
    model, llm_kwargs = model_and_kwargs()
    entity_volumes = [str(ROOT / p) for p in EXISTING] + [
        str(ROOT / "outputs/评测资产/工作记忆/形状卷/v3/frozen"),
        str(ROOT / "outputs/评测资产/工作记忆/形状卷/v4/frozen"),
    ]
    entities: set[str] = set()
    for vol in entity_volumes:
        entities |= load_entities(Path(vol))
    if args.recompute:
        saved = json.loads(Path(args.recompute).read_text(encoding="utf-8"))
        rows = saved.get("rows", [])
        for r in rows:
            r["hits"] = entity_hits(r.get("new_facets", []), r.get("query", ""), entities)
        summary = {
            "units": len(rows),
            "parse_fail": [r["unit"] for r in rows if not r.get("parse_ok")],
            "errors": [(r["unit"], r.get("error")) for r in rows if r.get("error")],
            "new_facets": sum(len(r.get("new_facets", [])) for r in rows),
            "hits": sum(len(r["hits"]) for r in rows),
            "hit_units": [r["unit"] for r in rows if r["hits"]],
            "seconds": sorted(r.get("seconds", 0) for r in rows),
            "cost_usd": saved.get("summary", {}).get("cost_usd"),
            "recompute": args.recompute,
        }
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False, indent=1))
        return 0 if summary["hits"] == 0 and not summary["parse_fail"] and not summary["errors"] else 1

    units = load_units()
    print(f"[precheck] units={len(units)} entities={len(entities)} model={model}", flush=True)

    costs: list[float] = []
    sem = asyncio.Semaphore(args.concurrency)

    async def one(u: dict) -> dict:
        prompt = build_prompt(u["query"], u["subqueries"])
        started = time.monotonic()
        raw, err = "", ""
        try:
            async with sem:
                raw = await asyncio.wait_for(
                    create_chat_completion(
                        messages=[{"role": "user", "content": prompt}],
                        model=model, llm_provider="openai", temperature=0.2,
                        max_tokens=MAX_TOKENS, llm_kwargs=llm_kwargs,
                        cost_callback=costs.append,
                    ),
                    timeout=TIMEOUT_S,
                )
        except Exception as exc:  # noqa: BLE001
            err = type(exc).__name__
        seconds = round(time.monotonic() - started, 1)
        parsed = _parse_plan_coverage(str(raw or ""), u["subqueries"]) if raw and not err else None
        new_facets = [f.text for f in parsed[0]] if parsed else []
        hits = entity_hits(new_facets, u["query"], entities) if new_facets else []
        return {**u, "new_facets": new_facets, "hits": hits, "seconds": seconds,
                "error": err, "parse_ok": parsed is not None}

    rows = await asyncio.gather(*(one(u) for u in units))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    total_cost = round(sum(float(c or 0) for c in costs), 6)
    summary = {
        "units": len(rows),
        "parse_fail": [r["unit"] for r in rows if not r["parse_ok"]],
        "errors": [(r["unit"], r["error"]) for r in rows if r["error"]],
        "new_facets": sum(len(r["new_facets"]) for r in rows),
        "hits": sum(len(r["hits"]) for r in rows),
        "hit_units": [r["unit"] for r in rows if r["hits"]],
        "seconds": sorted(r["seconds"] for r in rows),
        "cost_usd": total_cost,
    }
    out.write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0 if summary["hits"] == 0 and not summary["parse_fail"] and not summary["errors"] else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
