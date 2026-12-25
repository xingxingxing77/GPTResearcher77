# -*- coding: utf-8 -*-
"""plan/71 §11：核对输出额度对比实验（8192／16384／32768／65536）。

同一批 6 份存档报告，四个额度各跑 2 遍；只调核对调用，不重做研究、不改产品代码。
报告质量保护：正文文件指纹、字数、命中事实数四个额度必须完全一致。
等待上限只在实验进程里临时放宽到 600 秒（为量完整耗时）；产品里的 180 秒不动。

用法：
    .venv/Scripts/python.exe p144_a_check_cap_compare.py --out outputs/验收证据/plan71/check_cap_compare.json
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "outputs" / "评测资产" / "长期情景记忆" / "v4" / "scripts"))

import p140_c_plan70_acceptance as acc  # noqa: E402
import p143_a_false_decl_replay as p143  # noqa: E402
import p140_a_plan70_replay as replay  # noqa: E402
from gpt_researcher.stages import report_writer as product_writer  # noqa: E402
from gpt_researcher.utils.llm import create_chat_completion  # noqa: E402

UNITS = [
    "P70A_SV302_on", "P70A_SV303_on", "P70A_SV304_on",
    "P70A_SV311_on", "P70A_SV312_on", "P70B_SV308_on",
]
CAPS = [8192, 16384, 32768, 65536]
REPEATS = 2
EXPERIMENT_TIMEOUT_S = 600


class CostRecorder:
    def __init__(self) -> None:
        self.entries: list[float] = []

    def __call__(self, cost: float) -> None:
        try:
            self.entries.append(float(cost or 0))
        except (TypeError, ValueError):
            self.entries.append(0.0)

    @property
    def total(self) -> float:
        return round(sum(self.entries), 6)


def report_guard(record: dict) -> dict:
    body = replay.strip_declaration(record["report"])
    return {
        "report_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
        "report_chars": len(body),
        "report_hits": int((record.get("scoring") or {}).get("s4", 0)),
    }


async def run_arm(cap: int, units: list[dict]) -> dict:
    product_writer._ANSWER_COVERAGE_TIMEOUT_S = EXPERIMENT_TIMEOUT_S  # 只在本进程放宽
    model, llm_kwargs = replay.llm_backend()
    sem = asyncio.Semaphore(2)
    rows = []
    costs = CostRecorder()

    async def one(record: dict, repeat: int) -> dict:
        async def llm_call(prompt: str) -> str:
            async with sem:
                resp = await asyncio.wait_for(
                    create_chat_completion(
                        messages=[{"role": "user", "content": prompt}],
                        model=model, llm_provider="openai", temperature=0.2,
                        max_tokens=cap, llm_kwargs=llm_kwargs,
                        cost_callback=costs,
                    ),
                    timeout=EXPERIMENT_TIMEOUT_S,
                )
            return str(resp or "")

        body = replay.strip_declaration(record["report"])
        facets = [f["text"] for f in record["facet_rows"]]
        started = time.monotonic()
        statuses, meta = await product_writer.check_answer_coverage_llm(
            record["query"], facets, body, llm_call
        )
        seconds = round(time.monotonic() - started, 1)
        detail = []
        if statuses is not None:
            for i, f in enumerate(record["facet_rows"]):
                detail.append({"index": f["index"], "status": statuses[i], "truth": f["truth"]})
        return {"unit": record["unit"], "repeat": repeat, "seconds": seconds,
                "meta": meta, "parse_ok": statuses is not None, "rows": detail}

    for repeat in range(1, REPEATS + 1):
        rows += await asyncio.gather(*(one(u, repeat) for u in units))

    completed = [r for r in rows if r["parse_ok"]]
    detail_rows = [x for r in completed for x in r["rows"]]
    times = sorted(r["seconds"] for r in rows)
    p95 = times[max(1, int(0.95 * len(times) + 0.999999)) - 1] if times else None
    summary = {
        "cap": cap,
        "calls": len(rows),
        "parse_fail": [f"{r['unit']}#{r['repeat']}" for r in rows if not r["parse_ok"]],
        "empty_or_parse_rate": round(sum(1 for r in rows if not r["parse_ok"]) / len(rows), 4),
        "seconds": times,
        "median": statistics.median(times) if times else None,
        "p95": p95,
        "max": max(times) if times else None,
        "status_counts": {s: sum(1 for x in detail_rows if x["status"] == s)
                          for s in ("answered", "missing", "unknown")},
        "flips": [{"unit": r["unit"], "index": x["index"]}
                  for r in completed for x in r["rows"]
                  if x["status"] == "answered" and x["truth"] == "missed"],
        "false_missing": [{"unit": r["unit"], "index": x["index"]}
                          for r in completed for x in r["rows"]
                          if x["status"] == "missing" and x["truth"] == "answered"],
        "cost_usd": costs.total,
    }
    return {"summary": summary, "rows": rows,
            "guard": {u["unit"]: report_guard(u) for u in units}}


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    replay.load_env()
    all_records = {r["unit"]: acc.effective(r) for r in p143.load_records()}
    units = [all_records[u] for u in UNITS]
    guards = {u["unit"]: report_guard(u) for u in units}
    print(f"[cap-compare] units={len(units)} caps={CAPS} repeats={REPEATS}", flush=True)

    arms = []
    for cap in CAPS:
        print(f"[cap-compare] arm {cap} ...", flush=True)
        arm = await run_arm(cap, units)
        arms.append(arm)
        s = arm["summary"]
        print(json.dumps({"cap": cap, "median": s["median"], "p95": s["p95"],
                          "max": s["max"], "parse_fail": len(s["parse_fail"]),
                          "flips": len(s["flips"]), "false_missing": len(s["false_missing"]),
                          "cost": s["cost_usd"]}, ensure_ascii=False), flush=True)

    # 报告质量保护：四个额度必须用同一份正文、同一份命中事实
    guard_ok = all(arm.get("guard") == guards for arm in arms)
    result = {"units": UNITS, "caps": CAPS, "repeats": REPEATS,
              "report_guard": guards, "guard_ok": guard_ok, "arms": arms}
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"guard_ok": guard_ok,
                      "arms": [{k: a["summary"][k] for k in
                                ("cap", "median", "p95", "max", "empty_or_parse_rate",
                                 "flips", "false_missing", "cost_usd")} for a in arms]},
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
