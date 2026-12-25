# -*- coding: utf-8 -*-
"""plan/71 第 4 步回归：在新跑 24 个单元的存档报告上重放答案核对（验证 6 个误声明翻正）。

数据是报告 104 的 24 个开启单元（P70A/P70B，含补跑替换），真值用当时的评估员标签＋
用户裁决（与 p140_c final 同口径）。只调产品核对函数，不重做研究。

用法：
    .venv/Scripts/python.exe p143_a_false_decl_replay.py --out outputs/验收证据/plan71/false_decl_replay.json

判据：6 个误声明全部翻成“已答”；真值没答却记已答 = 0；记未能确认但真值已答 ≤1。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "outputs" / "评测资产" / "长期情景记忆" / "v4" / "scripts"))

import p140_c_plan70_acceptance as acc  # noqa: E402
import p140_a_plan70_replay as replay  # noqa: E402
from gpt_researcher.stages import report_writer as product_writer  # noqa: E402

TARGETS = [
    ("P70A_SV303_on", 0), ("P70A_SV303_on", 7), ("P70A_SV304_on", 2),
    ("P70A_SV311_on", 1), ("P70A_SV311_on", 2), ("P70A_SV312_on", 1),
]


def split(s: str | None) -> list[str]:
    return [p.strip() for p in (s or "").split(",") if p.strip()]


def roots(spec: str) -> list[tuple[Path, str]]:
    out = []
    for part in split(spec):
        path, _, tag = part.rpartition(":")
        out.append((Path(path), tag or Path(path).name))
    return out


def load_records() -> list[dict]:
    base = ROOT / "outputs/验收证据/plan70/acceptance"
    answered_a, answered_b = acc.merge_votes([
        (split("outputs/验收证据/plan70/acceptance/ratings_A_p70a_answered.json"),
         split("outputs/验收证据/plan70/acceptance/ratings_B_p70a_answered.json"),
         "outputs/验收证据/plan70/acceptance/blind_p70a/blind_pkg_key.json"),
        (split("outputs/验收证据/plan70/acceptance/ratings_A_p70b_answered.json"),
         split("outputs/验收证据/plan70/acceptance/ratings_B_p70b_answered.json"),
         "outputs/验收证据/plan70/acceptance/blind_p70b/blind_pkg_key.json"),
    ], "answered")
    asked_a, asked_b = acc.merge_votes([
        (split("outputs/验收证据/plan70/acceptance/ratings_A_p70a_asked.json"),
         split("outputs/验收证据/plan70/acceptance/ratings_B_p70a_asked.json"),
         "outputs/验收证据/plan70/acceptance/asked_p70a/asked_pkg_key.json"),
        (split("outputs/验收证据/plan70/acceptance/ratings_A_p70b_asked.json"),
         split("outputs/验收证据/plan70/acceptance/ratings_B_p70b_asked.json"),
         "outputs/验收证据/plan70/acceptance/asked_p70b/asked_pkg_key.json"),
    ], "asked_by_user")
    return acc.load_records(
        roots("outputs/评测资产/工作记忆/形状卷/v3/work/p70a:p70a,outputs/评测资产/工作记忆/形状卷/v3/work/p70a_pass2:p70b"),
        ROOT / "outputs/评测资产/工作记忆/形状卷/v3/frozen",
        answered_a, answered_b, acc._adj(str(base / "adjudications.json"), ("answered", "missed")),
        asked_a, asked_b, acc._adj(str(base / "asked_adjudications.json"), ("asked", "beyond")),
        roots("outputs/评测资产/工作记忆/形状卷/v3/work/p70a_retry:p70a,outputs/评测资产/工作记忆/形状卷/v3/work/p70a_pass2_retry:p70b"),
    )


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--concurrency", type=int, default=2)
    args = ap.parse_args()
    replay.load_env()
    model, llm_kwargs = replay.llm_backend()
    records = [acc.effective(r) for r in load_records()]
    records = [r for r in records if r["state"] == "on" and not r["fault"]]
    print(f"[false-decl] units={len(records)} model={model}", flush=True)

    sem = asyncio.Semaphore(args.concurrency)
    costs: list[float] = []

    async def one(r: dict) -> dict:
        # 并发闸放在核对函数外面：产品的 180 秒等待上限只量真实模型调用，
        # 不把排队等并发的时间算进去（plan/73 重放时发现排队会把 17/24 单元误判超时）。
        async with sem:
            async def llm_call(prompt: str) -> str:
                raw, _sec, err = await replay.call_llm(prompt, _Recorder(costs))
                if err:
                    raise RuntimeError(err)
                return raw

            body = replay.strip_declaration(r["report"])
            facets = [f["text"] for f in r["facet_rows"]]
            started = time.monotonic()
            statuses, meta = await product_writer.check_answer_coverage_llm(
                r["query"], facets, body, llm_call
            )
            retry_meta = None
            if statuses is None:  # 分诊补跑一次，两次结果都留
                retry_meta, meta = meta, None
                statuses, meta = await product_writer.check_answer_coverage_llm(
                    r["query"], facets, body, llm_call
                )
            seconds = round(time.monotonic() - started, 1)
            rows = []
            if statuses is not None:
                for i, f in enumerate(r["facet_rows"]):
                    rows.append({"index": f["index"], "status": statuses[i], "truth": f["truth"]})
            return {"unit": r["unit"], "pass": r["pass"], "seconds": seconds,
                    "meta": meta, "retry_meta": retry_meta, "rows": rows,
                    "parse_ok": statuses is not None}

    class _Recorder:
        def __init__(self, sink):
            self.sink = sink

        def __call__(self, cost):
            self.sink.append(float(cost or 0))

    results = await asyncio.gather(*(one(r) for r in records))
    by = {r["unit"]: r for r in results}
    target_rows = []
    for unit, idx in TARGETS:
        row = next((x for x in by.get(unit, {}).get("rows", []) if x["index"] == idx), None)
        target_rows.append({"unit": unit, "index": idx,
                            "status": row["status"] if row else None,
                            "truth": row["truth"] if row else None})
    unknown_answered = [(r["unit"], x["index"]) for r in results if r["parse_ok"]
                        for x in r["rows"] if x["status"] == "unknown" and x["truth"] == "answered"]
    flipped = [(r["unit"], x["index"]) for r in results if r["parse_ok"]
               for x in r["rows"] if x["status"] == "answered" and x["truth"] == "missed"]
    summary = {
        "units": len(results),
        "parse_fail": [r["unit"] for r in results if not r["parse_ok"]],
        "targets": target_rows,
        "targets_all_answered": all(t["status"] == "answered" for t in target_rows),
        "unknown_but_truth_answered": unknown_answered,
        "truth_missed_but_answered": flipped,
        "status_counts": {s: sum(1 for r in results if r["parse_ok"] for x in r["rows"] if x["status"] == s)
                          for s in ("answered", "missing", "unknown")},
        "seconds": sorted(r["seconds"] for r in results),
        "cost_usd": round(sum(costs), 6),
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "rows": results}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    ok = (summary["targets_all_answered"] and not flipped and len(unknown_answered) <= 1
          and not summary["parse_fail"])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
