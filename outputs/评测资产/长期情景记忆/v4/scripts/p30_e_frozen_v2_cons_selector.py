# -*- coding: utf-8 -*-
"""冻结集 v2 选择器（原集合、宽松提示词基线）：空返回相关查询 × 5 遍，行级 6 并发。

输出：frozen_v2_cons_selector_input.json / frozen_v2_cons_selector_key.json /
      frozen_v2_cons_selector_lenient{1..5}_results.json / frozen_v2_cons_s3_result.json
"""
import asyncio
import hashlib
import json
import os
import re
import sys
import io
import time
from collections import Counter, defaultdict
from pathlib import Path

import httpx

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
FROZEN = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen"
WORK = FROZEN / "work"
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

frozen = json.loads((FROZEN / "frozen_set_v2.json").read_text(encoding="utf-8"))
frozenq = {q["id"]: q for q in frozen["queries"]}
scores = json.loads((WORK / "frozen_v2_cons_rerank_scores_k20_10.json").read_text(encoding="utf-8"))
judge = json.loads((WORK / "frozen_v2_cons_judge_result.json").read_text(encoding="utf-8"))
summary = {m["memory_id"]: m["summary"] for m in json.loads(
    (WORK / "write_side_summary.json").read_text(encoding="utf-8"))}

empty_relevant = [r["qid"] for r in judge["rows"] if r["empty"] and r["label"] != "irrelevant"]

rows, key = [], []
for qid in empty_relevant:
    ordered_mids = [m for m, _ in sorted(scores[qid].get("scores", {}).items(),
                                        key=lambda kv: (-kv[1], kv[0]))][:5]
    if not ordered_mids:
        continue
    cands = [{"memory_id": m, "rerank_rank": i + 1,
              "rerank_score": scores[qid]["scores"][m]} for i, m in enumerate(ordered_mids)]
    cands.sort(key=lambda c: SHA(f"frozenv2|{qid}|{c['memory_id']}"))
    input_cands = []
    for label, c in zip(["A", "B", "C", "D", "E"], cands):
        input_cands.append({"label": label, "text": summary[c["memory_id"]]})
        key.append({"qid": qid, "label": label, "memory_id": c["memory_id"],
                    "rerank_rank": c["rerank_rank"], "rerank_score": c["rerank_score"],
                    "rerank_rank_all": {m: i + 1 for i, (m, _) in enumerate(sorted(
                        scores[qid].get("scores", {}).items(), key=lambda kv: (-kv[1], kv[0])))},
                    "is_evidence": c["memory_id"] in set(frozenq[qid].get("evidence") or [])})
    rows.append({"qid": qid, "query": frozenq[qid]["q"], "candidates": input_cands})

(WORK / "frozen_v2_cons_selector_input.json").write_text(json.dumps({
    "note": "冻结集 v2 空返回相关查询的选择器输入：A-E 打乱，只给查询和候选文字。",
    "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
(WORK / "frozen_v2_cons_selector_key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"[selector] 空返回相关查询 {len(rows)} 条 × {PASSES} 遍")


def load_env():
    env = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("ARK_") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def user_message(row):
    lines = [f"用户查询：{row['query']}", "", "候选记忆："]
    for c in row["candidates"]:
        lines.append(f"[{c['label']}] {c['text']}")
    lines += ["", "只输出 JSON：", '{"choice": "A|B|C|D|E|none", "confidence": "高|中|低", "reason": "一句话说明"}']
    return "\n".join(lines)


def parse(text):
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
    if choice not in ("A", "B", "C", "D", "E", "none"):
        return None
    return {"choice": choice,
            "confidence": str(obj.get("confidence", "")).strip() or "中",
            "reason": str(obj.get("reason", "")).strip()}


async def call(client, sem, row, model, base, api_key):
    body = {"model": model, "max_tokens": MAX_TOKENS, "temperature": 0.0,
            "system": SYSTEM_LENIENT, "messages": [{"role": "user", "content": user_message(row)}]}
    headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
    for attempt in range(2):
        async with sem:
            try:
                response = await client.post(f"{base}/v1/messages", headers=headers,
                                             json=body, timeout=TIMEOUT_S)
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
    env = load_env()
    api_key = env["ARK_API_KEY"]
    base = env.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding").rstrip("/")
    model = env.get("ARK_GATE_MODEL", "glm-5.3-flash")
    totals = {"calls": 0, "errors": 0, "in_tok": 0, "out_tok": 0}
    started = time.perf_counter()
    all_results = []
    async with httpx.AsyncClient(timeout=TIMEOUT_S + 30.0, trust_env=False) as client:
        for pass_no in range(1, PASSES + 1):
            sem = asyncio.Semaphore(CONCURRENCY)

            async def one(row):
                text, err, usage = await call(client, sem, row, model, base, api_key)
                totals["calls"] += 1
                totals["in_tok"] += usage["input_tokens"]
                totals["out_tok"] += usage["output_tokens"]
                parsed = parse(text)
                if parsed is None:
                    totals["errors"] += 1
                return {"qid": row["qid"], "pass": pass_no,
                        "choice": parsed["choice"] if parsed else None,
                        "confidence": parsed["confidence"] if parsed else None,
                        "reason": parsed["reason"] if parsed else None,
                        "error": err.get("error")}

            res = await asyncio.gather(*(one(row) for row in rows))
            all_results.extend(res)
            (WORK / f"frozen_v2_cons_selector_lenient{'' if pass_no == 1 else pass_no}_results.json").write_text(
                json.dumps({"meta": {"pass": pass_no, "variant": "lenient", "model": model,
                                     "max_tokens": MAX_TOKENS, "concurrency": CONCURRENCY},
                            "rows": res}, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"[selector] pass {pass_no}/{PASSES} calls={totals['calls']} errors={totals['errors']}",
                  flush=True)

    kmap = {(k["qid"], k["label"]): k for k in key}
    by_q = defaultdict(list)
    for r in all_results:
        if r["choice"]:
            by_q[r["qid"]].append(r["choice"])
    s3_rows = []
    for row in rows:
        qid = row["qid"]
        cs = [c for c in by_q.get(qid, []) if c in ("A", "B", "C", "D", "E")]
        m = None
        if cs:
            choice, n = Counter(cs).most_common(1)[0]
            m = choice if n >= 2 else None
        if m:
            returned = [kmap[(qid, m)]["memory_id"]]
            mode = "majority"
        else:
            ranked = sorted({k["label"] for k in key if k["qid"] == qid},
                            key=lambda l: kmap[(qid, l)]["rerank_rank"])[:3]
            returned = [kmap[(qid, l)]["memory_id"] for l in ranked]
            mode = "top3_fallback"
        s3_rows.append({"qid": qid, "choice_stability": dict(Counter(cs)),
                        "mode": mode, "returned": returned})
    (WORK / "frozen_v2_cons_s3_result.json").write_text(json.dumps({
        "note": "冻结集 v2 S3：5 遍宽松选择器多数投票，无多数时 top3 兜底（原集合）。",
        "meta": {"model": model, "passes": PASSES, "concurrency": CONCURRENCY,
                 "calls": totals["calls"], "errors": totals["errors"],
                 "usage": {"input_tokens": totals["in_tok"], "output_tokens": totals["out_tok"]},
                 "elapsed_s": round(time.perf_counter() - started, 1)},
        "rows": s3_rows,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print("[done] S3 查询数:", len(s3_rows), "modes:", dict(Counter(r["mode"] for r in s3_rows)))
    print("tokens:", totals)


if __name__ == "__main__":
    asyncio.run(main())
