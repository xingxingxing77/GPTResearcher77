# -*- coding: utf-8 -*-
"""任务3：扩写集合上空返回相关查询的宽松选择器 5 遍 + 多数投票 + top3 兜底。

输出：dev/p26_enriched_selector_*.json、dev/p26_enriched_s3_result.json
"""
import asyncio
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import httpx

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/memory_eval_v4/dev"
MAX_TOKENS = 8192
CONCURRENCY = 6
TIMEOUT_S = 120.0
PASSES = 5
SHA = lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()

SYSTEM_LENIENT = (
    "你是记忆选择器。给定一个用户查询和 5 条候选记忆，请选出最能帮助用户回答查询的一条。\n"
    "规则：\n"
    "1. 必须从 A、B、C、D、E 中选一条；只有当你判断五条都与查询完全无关时，才能选 none。\n"
    "2. 只要候选提供了与查询相关的部分关键事实、数据或背景，就选它；不要因为缺少具体数值、缺少分省细节、答案不完整而选 none。\n"
    "3. 如果多条都有用，选信息量最大、与查询最直接相关的一条。\n"
    "4. 如果候选包含与查询冲突/过时的信息，不要选它；如果五条都冲突或无关，选 none。\n"
    "5. 只依据候选文字判断，不联网、不猜测候选之外的信息。\n"
    "6. 只输出 JSON，不要输出其他文字。"
)

dev = json.loads((DEV / "dev_set_v2.json").read_text(encoding="utf-8"))
devq = {q["id"]: q for q in dev["queries"]}
scores = json.loads((DEV / "p26_enriched_rerank_scores_k20_10.json").read_text(encoding="utf-8"))
judge = json.loads((DEV / "p26_enriched_judge_result.json").read_text(encoding="utf-8"))
summary = {m["memory_id"]: m["summary"] for m in json.loads(
    (DEV / "memory_full_text.json").read_text(encoding="utf-8"))}
p26texts = json.loads((ROOT / "outputs/memory_eval_v4/frozen/work/p26_enriched_texts.json").read_text(encoding="utf-8"))["texts"]
for mid8, text in p26texts.items():
    for full_id in list(summary):
        if full_id.startswith(mid8):
            summary[full_id] = text

empty_relevant = [r["qid"] for r in judge["rows"] if r["empty"]]


def build_input(only_qids=None):
    rows, key = [], []
    for qid in empty_relevant:
        if only_qids is not None and qid not in only_qids:
            continue
        ordered = [m for m, _ in sorted(scores.get(qid, {}).get("scores", {}).items(),
                                        key=lambda kv: (-kv[1], kv[0]))][:5]
        if not ordered:
            continue
        cands = [{"memory_id": m, "rerank_rank": i + 1, "rerank_score": scores[qid]["scores"][m]}
                 for i, m in enumerate(ordered)]
        cands.sort(key=lambda c: SHA(f"p26sel|{qid}|{c['memory_id']}"))
        input_cands = []
        for label, c in zip(["A", "B", "C", "D", "E"], cands):
            input_cands.append({"label": label, "text": summary[c["memory_id"]]})
            key.append({"qid": qid, "label": label, "memory_id": c["memory_id"],
                        "rerank_rank": c["rerank_rank"], "rerank_score": c["rerank_score"],
                        "is_evidence": c["memory_id"] in set(devq[qid].get("evidence") or [])})
        rows.append({"qid": qid, "query": devq[qid]["q"], "candidates": input_cands})
    return rows, key


def load_env():
    env = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("ARK_") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def user_message(row):
    labels = [c["label"] for c in row["candidates"]]
    lines = [f"用户查询：{row['query']}", "", "候选记忆："]
    for c in row["candidates"]:
        lines.append(f"[{c['label']}] {c['text']}")
    lines += ["", "只输出 JSON：",
              '{"choice": "' + "|".join(labels) + '|none", "confidence": "高|中|低", "reason": "一句话说明"}']
    return "\n".join(lines)


def parse(text, valid_labels):
    if not text:
        return None
    m = re.search(r"\{[\s\S]*\}", text)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except Exception:
        return None
    choice = str(obj.get("choice", "")).strip().upper()
    if choice == "NONE":
        choice = "none"
    if choice not in list(valid_labels) + ["none"]:
        return None
    return {"choice": choice,
            "confidence": str(obj.get("confidence", "")).strip() or "中",
            "reason": str(obj.get("reason", "")).strip()}


async def call(client, sem, row):
    body = {"model": MODEL, "max_tokens": MAX_TOKENS, "temperature": 0.0,
            "system": SYSTEM_LENIENT, "messages": [{"role": "user", "content": user_message(row)}]}
    headers = {"x-api-key": KEY, "anthropic-version": "2023-06-01"}
    for attempt in range(2):
        async with sem:
            try:
                response = await client.post(f"{BASE}/v1/messages", headers=headers, json=body, timeout=TIMEOUT_S)
            except Exception:
                if attempt == 0:
                    await asyncio.sleep(3)
                    continue
                return None, {"error": "exception"}, {"input_tokens": 0, "output_tokens": 0}
        if response.status_code == 200:
            data = response.json()
            text = "".join(b.get("text", "") for b in data.get("content", [])
                           if isinstance(b, dict) and b.get("type") == "text")
            u = data.get("usage") or {}
            return text, {}, {"input_tokens": u.get("input_tokens") or 0,
                              "output_tokens": u.get("output_tokens") or 0}
        if attempt == 0 and response.status_code in (429, 500, 502, 503, 529):
            await asyncio.sleep(5)
            continue
        return None, {"error": f"HTTP {response.status_code}"}, {"input_tokens": 0, "output_tokens": 0}
    return None, {"error": "unknown"}, {"input_tokens": 0, "output_tokens": 0}


async def main():
    global KEY, BASE, MODEL
    env = load_env()
    KEY = env["ARK_API_KEY"]
    BASE = env.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding").rstrip("/")
    MODEL = env.get("ARK_GATE_MODEL", "glm-5.3-flash")
    # 合并模式：只补跑此前被跳过（候选<5）的查询；已有结果文件保留
    only = None
    if (DEV / "p26_enriched_selector_key.json").exists():
        done = {k["qid"] for k in json.loads((DEV / "p26_enriched_selector_key.json").read_text(encoding="utf-8"))}
        only = {q for q in empty_relevant if q not in done}
        print(f"[selector] 合并模式：补跑 {len(only)} 条（已完成 {len(done)} 条保留）")
    rows, key = build_input(only_qids=only)
    if not rows:
        print("[selector] 无需补跑")
        return
    key_path = DEV / "p26_enriched_selector_key.json"
    if only is not None:
        old_key = json.loads(key_path.read_text(encoding="utf-8"))
        key = old_key + key
    (DEV / "p26_enriched_selector_input.json").write_text(
        json.dumps({"note": "任务3：扩写集合上空返回相关查询的选择器输入（可变候选数 1-5）。", "rows": rows},
                   ensure_ascii=False, indent=1), encoding="utf-8")
    key_path.write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[selector] 本轮 {len(rows)} 条 × {PASSES} 遍")

    totals = {"calls": 0, "errors": 0, "in_tok": 0, "out_tok": 0}
    started = time.perf_counter()
    all_results = []
    async with httpx.AsyncClient(timeout=TIMEOUT_S + 30.0, trust_env=False) as client:
        for pass_no in range(1, PASSES + 1):
            res = []
            sem_chunk = asyncio.Semaphore(CONCURRENCY)
            for row in rows:
                labels = {c["label"] for c in row["candidates"]}
                text, err, usage = await call(client, sem_chunk, row)
                totals["calls"] += 1
                totals["in_tok"] += usage["input_tokens"]
                totals["out_tok"] += usage["output_tokens"]
                parsed = parse(text, labels)
                if parsed is None:
                    totals["errors"] += 1
                res.append({"qid": row["qid"], "pass": pass_no,
                            "choice": parsed["choice"] if parsed else None,
                            "confidence": parsed["confidence"] if parsed else None,
                            "reason": parsed["reason"] if parsed else None,
                            "error": err.get("error")})
            all_results.extend(res)
            suffix = f"{pass_no}" if pass_no > 1 else ""
            fname = DEV / f"p26_enriched_selector_extra{suffix}_results.json"
            fname.write_text(
                json.dumps({"meta": {"pass": pass_no}, "rows": res}, ensure_ascii=False, indent=1),
                encoding="utf-8")
            print(f"[selector] 遍 {pass_no}/{PASSES} errors={totals['errors']}", flush=True)

    # 合并已完成的 27 条结果与本轮补跑结果
    kmap = {(k["qid"], k["label"]): k for k in key}
    by_q = defaultdict(list)
    for fname in [DEV / f"p26_enriched_selector_lenient{'' if i == 1 else i}_results.json" for i in range(1, 6)]:
        if fname.exists():
            for r in json.loads(fname.read_text(encoding="utf-8"))["rows"]:
                if r["choice"]:
                    by_q[r["qid"]].append(r["choice"])
    for r in all_results:
        if r["choice"]:
            by_q[r["qid"]].append(r["choice"])

    s3_rows = []
    for qid in sorted({k["qid"] for k in key}):
        cs = [c for c in by_q.get(qid, []) if c in ("A", "B", "C", "D", "E")]
        valid = {k["label"] for k in key if k["qid"] == qid}
        cs = [c for c in cs if c in valid]
        m = None
        if cs:
            choice, n = Counter(cs).most_common(1)[0]
            m = choice if n >= 2 else None
        if m:
            returned = [kmap[(qid, m)]["memory_id"]]
            mode = "majority"
        else:
            ranked = sorted(valid, key=lambda l: kmap[(qid, l)]["rerank_rank"])[:3]
            returned = [kmap[(qid, l)]["memory_id"] for l in ranked]
            mode = "top3_fallback"
        s3_rows.append({"qid": qid, "choice_stability": dict(Counter(cs)), "mode": mode, "returned": returned})
    (DEV / "p26_enriched_s3_result.json").write_text(json.dumps({
        "note": "任务3：扩写集合 S3（多数投票 + top3 兜底；候选不足 5 条时按实际数量选择/兜底）。",
        "meta": {"model": MODEL, "passes": PASSES,
                 "extra_calls": totals["calls"], "extra_errors": totals["errors"],
                 "extra_usage": {"input_tokens": totals["in_tok"], "output_tokens": totals["out_tok"]},
                 "elapsed_s": round(time.perf_counter() - started, 1)},
        "rows": s3_rows,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print("[done] S3 覆盖查询数:", len(s3_rows))
    print("本轮 tokens:", totals)


if __name__ == "__main__":
    asyncio.run(main())
