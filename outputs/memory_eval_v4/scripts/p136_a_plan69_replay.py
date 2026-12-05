"""plan/69 §3.1 校准重放门（p136_a）。

对现有 21 个开启组跑，按附录 A 提示词 v1 调快速模型判"报告答没答每个方面"，
输出逐方面结果、耗时与真值对照（真值只作对照读数，不回写）。

用法：
  python p136_a_plan69_replay.py --round r1 --out outputs/plan69/replay_r1

口径（plan/69 附录 B）：
- 方面清单取自 meta.task_state.facets（按 facet_id 排序）；
- 报告正文剥掉"## 未覆盖/未完成方面"小节；
- 真值尺子 (i)：方面原文命中某条事实的一个完整模式（与判分器 S1 同一套
  pattern_match）→ 该方面对应事实的报告命中全真=已答、全假=未答、混合=剔除；
- 超时安全上限 300 秒（为拿到真实耗时分布供门 d 线使用，不作产品口径）。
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

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "outputs" / "memory_eval_v4" / "scripts"))
import p130_d_wm_compute as base  # noqa: E402

sys.path.insert(0, str(ROOT))
from gpt_researcher.utils.llm import create_chat_completion  # noqa: E402

# plan/69 附录 A 提示词 v1（原文，校准通过后回填 plan/69 §6）
PROMPT_V1 = """你是研究报告的答案覆盖检查器。给定原始任务、任务拆出的方面清单和报告正文，逐个判断：报告正文是否回答了该方面。

判定规则：
1. 报告正文里有针对该方面的具体陈述，才算已回答。只是出现相关的话题、名词或小标题，而没有给出该方面所要的具体信息，算未回答。
2. 只看报告正文。不要用你自己的知识替报告补答，也不要评价回答对不对、全不全。
3. 方面清单里的每一个方面都要给出结论，一个都不能漏。
4. 判“已回答”时，从报告正文原样摘录一句能回答该方面的话；判“未回答”时 quote 留空。

只输出 JSON，不要解释：
{"answers": [{"facet_index": 0, "answered": true, "quote": "报告原句"}, {"facet_index": 1, "answered": false, "quote": ""}]}
facet_index 从 0 开始，与方面清单顺序一致；条数必须等于方面数。"""

DECL_RE = re.compile(r"##\s*未覆盖/未完成方面\s*\n.*$", re.S)

RUN_GROUPS = [
    (ROOT / "outputs/wm_eval_shapes_v2/work/p68a_on", ROOT / "outputs/wm_eval_shapes_v2/frozen",
     ROOT / "outputs/wm_eval_shapes_v2/work/computed_p68a_on", "on"),
    (ROOT / "outputs/wm_eval_shapes_v2/work/p68a_on_retry", ROOT / "outputs/wm_eval_shapes_v2/frozen",
     ROOT / "outputs/wm_eval_shapes_v2/work/computed_p68a_on_retry", "on"),
    (ROOT / "outputs/wm_eval_domains/work/p68b_on", ROOT / "outputs/wm_eval_domains/frozen",
     ROOT / "outputs/wm_eval_domains/work/computed_p68b_on", "on"),
    (ROOT / "outputs/wm_eval_domains/work/p67b_r2", ROOT / "outputs/wm_eval_domains/frozen",
     ROOT / "outputs/wm_eval_domains/work/computed_p67b_r2", "on"),
]


def load_env() -> None:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    base_url = os.environ["ARK_BASE_URL"].rstrip("/")
    os.environ["OPENAI_BASE_URL"] = base_url + "/v3"
    os.environ["OPENAI_API_KEY"] = os.environ["ARK_API_KEY"]


def strip_declaration(report: str) -> str:
    return DECL_RE.sub("", report or "").rstrip() + "\n"


def build_input(query: str, facets: list[dict], report_body: str) -> str:
    lines = [f"原始任务：{query}", "方面清单（编号从 0 开始）："]
    lines += [f"{i}. {f['text']}" for i, f in enumerate(facets)]
    lines.append("报告正文：")
    lines.append(report_body)
    return "\n".join(lines)


def facet_truth(facets: list[dict], task: dict, unit_facts: dict) -> list[dict]:
    """尺子 (i)：方面↔事实匹配 + 报告命中真值（混合=exclude）。"""
    out = []
    for i, f in enumerate(facets):
        matched = []
        for fact in task.get("facts", []):
            if any(base.pattern_match(f["text"], pat) for pat in fact.get("patterns", [])):
                fid = fact["id"]
                s4 = bool((unit_facts.get(fid) or {}).get("s4"))
                matched.append({"id": fid, "s4": s4})
        if not matched:
            cls = "unmatched"
        elif all(m["s4"] for m in matched):
            cls = "answered"
        elif not any(m["s4"] for m in matched):
            cls = "missed"
        else:
            cls = "mixed"
        out.append({"facet_index": i, "text": f["text"], "matched_facts": matched, "truth_i": cls})
    return out


async def judge_one(unit: str, query: str, facets: list[dict], report_body: str) -> dict:
    content = build_input(query, facets, report_body)
    started = time.monotonic()
    try:
        resp = await asyncio.wait_for(
            create_chat_completion(
                messages=[{"role": "user", "content": PROMPT_V1 + "\n\n" + content}],
                model="glm-5.3-flash",
                llm_provider="openai",
                temperature=0.2,
                max_tokens=8192,
            ),
            timeout=300,
        )
        elapsed = round(time.monotonic() - started, 1)
    except Exception as exc:
        return {"unit": unit, "error": type(exc).__name__, "seconds": round(time.monotonic() - started, 1)}
    parsed = None
    try:
        import json_repair
        parsed = json_repair.loads(resp)
    except Exception:
        parsed = None
    answers = (parsed or {}).get("answers") if isinstance(parsed, dict) else None
    valid = isinstance(answers, list) and len(answers) == len(facets) and all(
        isinstance(a, dict) and a.get("facet_index") == i for i, a in enumerate(answers)
    )
    rows = []
    for i, f in enumerate(facets):
        a = answers[i] if valid and i < len(answers) else {}
        answered = bool(a.get("answered"))
        quote = str(a.get("quote") or "")
        rows.append({
            "facet_index": i,
            "answered": answered,
            "quote": quote,
            "quote_ok": bool(quote) and quote in report_body,
            "quote_empty_ok": (not answered) or bool(quote),
        })
    return {"unit": unit, "seconds": elapsed, "chars": len(content), "parse_ok": valid, "rows": rows}


async def main_async(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    jobs = []
    truths = {}
    for gi, (work_dir, frozen_dir, computed_dir, state) in enumerate(RUN_GROUPS):
        tasks = {t["task_id"]: t for t in json.loads((frozen_dir / "tasks.json").read_text(encoding="utf-8"))["tasks"]}
        summary = json.loads((computed_dir / "plan67_summary.json").read_text(encoding="utf-8"))
        for d in sorted(p for p in work_dir.iterdir() if p.is_dir() and (p / "meta.json").exists()):
            unit = f"g{gi}:{d.name}"  # 组前缀防同名冲突（p68a_on 与 p67b_r2 等目录内单元同名）
            meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
            if (meta.get("task_state") or {}).get("plan_coverage_source") not in ("llm", "fallback"):
                continue  # 只重放开启组跑
            task = tasks.get(meta.get("task"))
            if not task:
                continue
            facets = sorted((meta["task_state"].get("facets") or []), key=lambda f: f.get("facet_id", 0))
            if not facets:
                continue
            report_body = strip_declaration((d / "report.md").read_text(encoding="utf-8"))
            unit_facts = {x["id"]: x for x in (summary["units"].get(d.name) or {}).get("facts", [])}
            truths[unit] = {
                "query": meta.get("query") or task.get("query") or "",
                "facets": facet_truth(facets, task, unit_facts),
            }
            jobs.append((unit, truths[unit]["query"], facets, report_body))
    print(f"[replay] units={len(jobs)} facets={sum(len(t['facets']) for t in truths.values())}", flush=True)
    results = []
    # 2 泳道，与批跑口径一致
    sem = asyncio.Semaphore(2)

    async def guarded(u, q, fs, rb):
        async with sem:
            r = await judge_one(u, q, fs, rb)
            print(f"[replay] {u}: {r.get('seconds')}s err={r.get('error')} parse_ok={r.get('parse_ok')}", flush=True)
            return r

    results = await asyncio.gather(*(guarded(*j) for j in jobs))
    (out_dir / "replay_rows.json").write_text(
        json.dumps({"results": results, "truths": truths}, ensure_ascii=False, indent=1), encoding="utf-8")

    # 汇总：门 a/b 线（尺子 i）初步数
    missed = answered = gate_a = gate_b = matched = 0
    wrong_idx = parse_fail = quote_fail = 0
    durs = []
    for r in results:
        durs.append(r.get("seconds") or 0)
        if r.get("error") or r.get("parse_ok") is False:
            parse_fail += 1
            continue
        for row, truth in zip(r["rows"], truths[r["unit"]]["facets"]):
            if row["answered"] and not row["quote_empty_ok"]:
                quote_fail += 1
            if truth["truth_i"] == "missed":
                missed += 1
                if row["answered"]:
                    gate_a += 1
            elif truth["truth_i"] == "answered":
                answered += 1
                if not row["answered"]:
                    gate_b += 1
            if truth["truth_i"] != "unmatched":
                matched += 1
    over120 = sum(1 for d in durs if d > 120)
    print(json.dumps({
        "matched_facets": matched, "truth_missed": missed, "truth_answered": answered,
        "gate_a_漏判(没答判已答)": gate_a, "gate_b_误判(已答判没答)": gate_b,
        "parse_fail": parse_fail, "quote_fail": quote_fail,
        "seconds_max": max(durs) if durs else None, "over120": over120,
    }, ensure_ascii=False))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    load_env()
    asyncio.run(main_async(Path(args.out)))


if __name__ == "__main__":
    main()
