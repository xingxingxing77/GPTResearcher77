"""plan85 附1 探针：问题 -> 事实清单 -> 报告侧状态。

用法（仓库根目录）：
  .venv/Scripts/python.exe -I outputs/plan85/evidence_129/p129_a_probe.py

只调用模型接口，不读写产品状态、不改产品代码。每次调用都存请求与原始响应。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path

import httpx
from json_repair import repair_json

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
WORK = HERE / "work"

# ---------- 端点（ARK 上的 GLM-5.3-Flash，2026-12-13 正式验收同型号） ----------
ENV_PATH = ROOT / ".env"
BASE_URL = ""
API_KEY = ""
MODEL = ""
SESSION_ID = ""
MAX_CALLS = 60
TIMEOUT_S = 240
MAX_FACTS = 30

DECL_HEADINGS = ("## 未覆盖/未完成方面", "## 需要确认的信息")

FACTS_PROMPT = """你是研究报告的问题拆解器。给你一个用户问题，请把它拆成需要回答的事实条目。

规则：
1. 每条只记一件事：subject（谁或什么）、attribute（问的是它的哪件事或哪个维度）、expected（期望答案的形态，如数值、日期、名称、做法、是否有、对比差异）。
2. 每条必须给出 anchor：该条目对应的用户问题原文中的一个连续片段，逐字复制，至少 2 个字。
3. 只拆用户问题里问到的内容；用户问题没提到的事物一律不写。
4. 一个问题涉及多个对象或多项对照时，按对象分别列出，不要合并成一条。
5. 最多 30 条；拆不出时宁可少列，不要编。

只输出 JSON，不要解释：
{"facts": [{"subject": "…", "attribute": "…", "expected": "…", "anchor": "问题原文连续片段"}]}"""

STATUS_PROMPT = """你是研究报告的核对器。给你原始问题、一份事实清单和报告正文。对清单里的每条事实，判断报告正文对它的交代属于哪一种：
- stated：报告给了针对这件事的具体陈述（数值、名称、做法、明确的否定等）；
- denied：报告明确说没有该信息、资料未提供、无法核实；
- absent：报告没有提到这件事。

规则：
1. 只看报告正文，不要用自己的知识补充。
2. stated 时必须从报告正文逐字摘录一句能支撑该条目的原句；摘录必须与正文逐字一致，不得改写、合并或调整语序。
3. denied 或 absent 时 quote 留空。
4. 只是出现相关名词或话题、没有针对这件事的具体陈述，算 absent。
5. 清单里每条都要给结论，一条都不能漏。

只输出 JSON，不要解释：
{"items": [{"index": 0, "status": "stated", "quote": "报告原句"}]}"""


def load_env() -> None:
    global BASE_URL, API_KEY, MODEL, SESSION_ID
    for line in ENV_PATH.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())
    BASE_URL = os.environ.get("PROBE_BASE_URL") or os.environ["OPENCODE_BASE_URL"].rstrip("/")
    API_KEY = os.environ.get("PROBE_API_KEY") or os.environ["OPENCODE_API_KEY"]
    MODEL = os.environ.get("PROBE_MODEL") or os.environ.get("OPENCODE_MODEL") or "deepseek-v4.1-flash"
    SESSION_ID = os.environ.get("PROBE_SESSION_ID") or "p129-probe"


def report_body(text: str) -> str:
    cut = min([i for i in (text.find(h) for h in DECL_HEADINGS) if i >= 0], default=-1)
    return (text[:cut] if cut >= 0 else text).rstrip()


def collect_units() -> list[dict]:
    units = []
    patterns = [
        ("v5", ROOT / "outputs/plan84/evidence_128/work", "PE"),
        ("v6", ROOT / "outputs/plan81/evidence_125/work/p81_v6_glm", "PG"),
    ]
    for volume, base, prefix in patterns:
        meta_paths = sorted(set(base.glob("*/meta.json")) | set(base.glob("*/*/meta.json")))
        for meta_path in meta_paths:
            unit_dir = meta_path.parent
            m = re.search(rf"({prefix}\d+)", unit_dir.name)
            if not m:
                continue
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            report_path = unit_dir / "report.md"
            if not report_path.exists():
                continue
            units.append(
                {
                    "volume": volume,
                    "unit_id": unit_dir.name,
                    "task_id": m.group(1),
                    "query": str(meta.get("query") or ""),
                    "report": report_body(report_path.read_text(encoding="utf-8")),
                    "meta_path": str(meta_path.relative_to(ROOT)),
                    "report_path": str(report_path.relative_to(ROOT)),
                }
            )
    return units


async def call_llm(client: httpx.AsyncClient, prompt: str) -> tuple[str, dict]:
    started = time.monotonic()
    response = await client.post(
        BASE_URL + "/chat/completions",
        headers={"Authorization": "Bearer " + API_KEY, "Content-Type": "application/json", "x-opencode-session": SESSION_ID},
        json={
            "model": MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2,
            "max_tokens": 65536,
        },
    )
    response.raise_for_status()
    data = response.json()
    text = str((data.get("choices") or [{}])[0].get("message", {}).get("content") or "")
    return text, {
        "seconds": round(time.monotonic() - started, 1),
        "model_returned": data.get("model"),
        "usage": data.get("usage"),
        "http_status": response.status_code,
    }


def parse_facts(raw: str) -> list[dict] | None:
    try:
        obj = json.loads(repair_json(raw or ""))
    except Exception:
        return None
    items = obj.get("facts") if isinstance(obj, dict) else None
    if not isinstance(items, list) or not items:
        return None
    facts = []
    for item in items[:MAX_FACTS]:
        if not isinstance(item, dict):
            return None
        row = {k: str(item.get(k) or "").strip() for k in ("subject", "attribute", "expected", "anchor")}
        if not row["attribute"] and not row["subject"]:
            return None
        facts.append(row)
    return facts


def parse_statuses(raw: str, count: int) -> list[dict] | None:
    try:
        obj = json.loads(repair_json(raw or ""))
    except Exception:
        return None
    items = obj.get("items") if isinstance(obj, dict) else None
    if not isinstance(items, list) or len(items) != count:
        return None
    by_index: dict[int, dict] = {}
    for item in items:
        if not isinstance(item, dict):
            return None
        idx = item.get("index")
        if type(idx) is not int or not 0 <= idx < count or idx in by_index:
            return None
        status = str(item.get("status") or "").strip()
        quote = str(item.get("quote") or "")
        if status not in ("stated", "denied", "absent"):
            return None
        by_index[idx] = {"status": status, "quote": quote}
    return [by_index[i] for i in range(count)]


async def run_unit(client: httpx.AsyncClient, unit: dict, counter: dict) -> dict:
    out_dir = WORK / unit["unit_id"]
    out_dir.mkdir(parents=True, exist_ok=True)
    record = {k: unit[k] for k in ("volume", "unit_id", "task_id", "meta_path", "report_path")}
    record["calls"] = []

    # 第 1 次：问题 -> 事实清单
    prompt1 = FACTS_PROMPT + "\n\n用户问题：\n" + unit["query"]
    (out_dir / "prompt_facts.txt").write_text(prompt1, encoding="utf-8")
    facts = None
    for attempt in (1, 2):
        if counter["calls"] >= MAX_CALLS:
            record["error"] = "call_cap"
            return record
        counter["calls"] += 1
        try:
            raw, meta = await call_llm(client, prompt1)
        except Exception as exc:  # noqa: BLE001
            meta = {"error": type(exc).__name__}
            raw = ""
        (out_dir / f"response_facts_raw_{attempt}.txt").write_text(raw, encoding="utf-8")
        record["calls"].append({"step": "facts", "attempt": attempt, **meta})
        facts = parse_facts(raw)
        if facts:
            break
    if not facts:
        record["error"] = "facts_parse_failed"
        return record
    (out_dir / "facts.json").write_text(json.dumps(facts, ensure_ascii=False, indent=1), encoding="utf-8")

    # 第 2 次：问题 + 清单 + 报告 -> 逐条状态
    listing = "\n".join(
        f"{i}. 主体：{f['subject']}；属性：{f['attribute']}；期望：{f['expected']}"
        for i, f in enumerate(facts)
    )
    prompt2 = (
        STATUS_PROMPT
        + "\n\n原始问题：\n" + unit["query"]
        + "\n\n事实清单（编号从 0 开始）：\n" + listing
        + "\n\n报告正文：\n" + unit["report"]
    )
    (out_dir / "prompt_status.txt").write_text(prompt2, encoding="utf-8")
    statuses = None
    for attempt in (1, 2):
        if counter["calls"] >= MAX_CALLS:
            record["error"] = "call_cap"
            return record
        counter["calls"] += 1
        try:
            raw, meta = await call_llm(client, prompt2)
        except Exception as exc:  # noqa: BLE001
            meta = {"error": type(exc).__name__}
            raw = ""
        (out_dir / f"response_status_raw_{attempt}.txt").write_text(raw, encoding="utf-8")
        record["calls"].append({"step": "status", "attempt": attempt, **meta})
        statuses = parse_statuses(raw, len(facts))
        if statuses:
            break
    if not statuses:
        record["error"] = "status_parse_failed"
        return record
    (out_dir / "statuses.json").write_text(json.dumps(statuses, ensure_ascii=False, indent=1), encoding="utf-8")
    record["ok"] = True
    return record


async def main() -> int:
    load_env()
    if not BASE_URL or not API_KEY:
        print("缺少 ARK_BASE_URL / ARK_API_KEY")
        return 2
    units = collect_units()
    print(f"units={len(units)} model={MODEL} base={BASE_URL}", flush=True)
    counter = {"calls": 0}
    semaphore = asyncio.Semaphore(3)

    async with httpx.AsyncClient(timeout=TIMEOUT_S, trust_env=False) as client:
        async def worker(unit: dict) -> dict:
            async with semaphore:
                try:
                    return await run_unit(client, unit, counter)
                except Exception as exc:  # noqa: BLE001
                    return {
                        "volume": unit["volume"],
                        "unit_id": unit["unit_id"],
                        "task_id": unit["task_id"],
                        "error": f"unhandled:{type(exc).__name__}",
                    }

        results = await asyncio.gather(*(worker(u) for u in units))

    run = {
        "model": MODEL,
        "base_url": BASE_URL,
        "max_calls": MAX_CALLS,
        "calls_used": counter["calls"],
        "units": results,
    }
    (HERE / "run.json").write_text(json.dumps(run, ensure_ascii=False, indent=1), encoding="utf-8")
    ok = sum(1 for r in results if r.get("ok"))
    print(f"calls={counter['calls']} ok_units={ok}/{len(units)}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
