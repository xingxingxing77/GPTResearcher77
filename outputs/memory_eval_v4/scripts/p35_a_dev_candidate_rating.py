# -*- coding: utf-8 -*-
"""读侧实验 B：候选级效用打分（dev 45 条选择器查询）。

每条查询的 5 个候选单独打 0/0.25/0.5/0.75/1.0；3 遍取中位数，最高分当选，并列按重排名次；
全部 0 则 top3 兜底。分数用 p24 修复后历史盲评分评估，不新评、不改记忆。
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
DEV = ROOT / "outputs/memory_eval_v4/dev"
MAX_TOKENS = 8192
PASSES = 3
CONCURRENCY = 6
TIMEOUT_S = 120.0
SHA = lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()

SYSTEM = (
    "你是记忆效用评估器。给定一个用户查询和 5 条候选记忆，请对每条候选**单独**打分：\n"
    "1.0 = 完整回答查询；0.75 = 基本可用，缺次要细节；0.5 = 部分回答，给了部分关键事实/背景，用户仍需补充；\n"
    "0.25 = 只沾边，或含与查询前提冲突/过时的说法；0 = 完全无关。\n"
    "规则：只依据候选文字；不要因为候选比参考答案短就扣分；候选明确说“语料没有 X”但给出相关已知事实，算部分回答 0.5；\n"
    "候选含与查询前提或常识冲突的说法，封顶 0.25；每条候选独立打分，不要互相比较。\n"
    "只输出 JSON 数组：[{\"label\":\"A\",\"score\":0.5,\"reason\":\"一句话\"}, ...]；不要输出解释或 Markdown。"
)

inp = json.loads((DEV / "p18_t_selector_input.json").read_text(encoding="utf-8"))
rows = inp["rows"]
key = json.loads((DEV / "p18_t_selector_key.json").read_text(encoding="utf-8"))
after = {(r["qid"], r["entry_id"]): float(r["final_score"]) for r in json.loads(
    (DEV / "p24_empty225_final_scores_after_fix.json").read_text(encoding="utf-8"))["rows"]}
kmap = {(k["qid"], k["label"]): k for k in key}
cand_scores = defaultdict(dict)
for k in key:
    cand_scores[k["qid"]][k["label"]] = after.get((k["qid"], k["entry_id"]))
baseline = json.loads((DEV / "p24_s3_fixed12_detail.json").read_text(encoding="utf-8"))["rows"]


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
    lines += ["", "请逐条打分，只输出 JSON 数组，元素包含 label/score/reason。"]
    return "\n".join(lines)


def parse(text, valid):
    if not text:
        return {}
    m = re.search(r"\[[\s\S]*\]", text)
    if not m:
        return {}
    try:
        arr = json.loads(m.group(0))
    except Exception:
        return {}
    out = {}
    for x in arr if isinstance(arr, list) else []:
        if not isinstance(x, dict):
            continue
        label = str(x.get("label", "")).strip().upper()
        try:
            score = float(x.get("score"))
        except Exception:
            continue
        if label in valid and score in (0.0, 0.25, 0.5, 0.75, 1.0):
            out[label] = {"score": score, "reason": str(x.get("reason", ""))[:200]}
    return out


async def call(client, sem, row, model, base, api_key):
    body = {"model": model, "max_tokens": MAX_TOKENS, "temperature": 0.0,
            "system": SYSTEM, "messages": [{"role": "user", "content": user_message(row)}]}
    headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
    for attempt in range(2):
        async with sem:
            try:
                r = await client.post(f"{base}/v1/messages", headers=headers, json=body, timeout=TIMEOUT_S)
            except Exception:
                if attempt == 0:
                    await asyncio.sleep(3)
                    continue
                return None, {"error": "exception"}, {"input_tokens": 0, "output_tokens": 0}
        if r.status_code == 200:
            data = r.json()
            txt = "".join(b.get("text", "") for b in data.get("content", [])
                          if isinstance(b, dict) and b.get("type") == "text").strip()
            u = data.get("usage") or {}
            if txt:
                return txt, {}, {"input_tokens": u.get("input_tokens") or 0,
                                 "output_tokens": u.get("output_tokens") or 0}
            if attempt == 0:
                await asyncio.sleep(3)
                continue
            return None, {"error": "empty"}, {"input_tokens": u.get("input_tokens") or 0,
                                              "output_tokens": u.get("output_tokens") or 0}
        if attempt == 0 and r.status_code in (429, 500, 502, 503, 529):
            await asyncio.sleep(5)
            continue
        return None, {"error": f"HTTP {r.status_code}"}, {"input_tokens": 0, "output_tokens": 0}
    return None, {"error": "unknown"}, {"input_tokens": 0, "output_tokens": 0}


async def main():
    env = load_env()
    api_key = env["ARK_API_KEY"]
    base = env.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding").rstrip("/")
    model = env.get("ARK_GATE_MODEL", "glm-5.3-flash")
    sem = asyncio.Semaphore(CONCURRENCY)
    totals = {"calls": 0, "errors": 0, "in_tok": 0, "out_tok": 0}
    ratings = defaultdict(lambda: defaultdict(list))
    started = time.perf_counter()
    async with httpx.AsyncClient(timeout=TIMEOUT_S + 30.0, trust_env=False) as client:
        for pass_no in range(1, PASSES + 1):
            async def one(row):
                valid = {c["label"] for c in row["candidates"]}
                text, err, usage = await call(client, sem, row, model, base, api_key)
                async with asyncio.Lock():
                    totals["calls"] += 1
                    totals["in_tok"] += usage["input_tokens"]
                    totals["out_tok"] += usage["output_tokens"]
                    if text is None:
                        totals["errors"] += 1
                return row["qid"], valid, parse(text, valid), err

            res = await asyncio.gather(*(one(row) for row in rows))
            for qid, valid, parsed, err in res:
                for label, v in parsed.items():
                    ratings[qid][label].append(v["score"])
            print(f"[rating] pass {pass_no}/{PASSES} calls={totals['calls']} errors={totals['errors']}",
                  flush=True)

    selected = {}
    for row in rows:
        qid = row["qid"]
        labels = [c["label"] for c in row["candidates"]]
        med = {}
        for label in labels:
            vals = ratings[qid].get(label, [])
            med[label] = sorted(vals)[len(vals) // 2] if vals else None
        valid = {l: s for l, s in med.items() if s is not None}
        if not valid:
            selected[qid] = {"labels": sorted(labels[:3], key=lambda l: kmap[(qid, l)]["rerank_rank"]),
                             "mode": "fallback_no_rating", "max": None}
            continue
        top = max(valid.values())
        if top <= 0:
            labels3 = sorted(labels, key=lambda l: kmap[(qid, l)]["rerank_rank"])[:3]
            selected[qid] = {"labels": labels3, "mode": "top3_fallback", "max": top}
        else:
            labels3 = [l for l, s in valid.items() if s == top]
            labels3.sort(key=lambda l: kmap[(qid, l)]["rerank_rank"])
            selected[qid] = {"labels": [labels3[0]], "mode": "max_score", "max": top}

    details = []
    cov = {0.5: 0, 0.75: 0, 1.0: 0}
    oracle_ok = 0
    for row in rows:
        qid = row["qid"]
        sel = selected[qid]
        ss = [cand_scores[qid].get(l) for l in sel["labels"] if cand_scores[qid].get(l) is not None]
        mx = max(ss) if ss else None
        for th in cov:
            if mx is not None and mx >= th:
                cov[th] += 1
        oracle = max((s for s in cand_scores[qid].values() if s is not None), default=None)
        if mx is not None and oracle is not None and mx == oracle:
            oracle_ok += 1
        details.append({"qid": qid, "selected": sel["labels"], "scores": {l: cand_scores[qid].get(l) for l in sel["labels"]},
                        "max": mx, "oracle": oracle, "mode": sel["mode"],
                        "baseline_choice": baseline.get(qid, {}).get("majority_choice"),
                        "baseline_returned": baseline.get(qid, {}).get("returned")})
    n = len(rows)
    eval_out = {
        "queries": n,
        "coverage_ge_0.5": {"hit": cov[0.5], "rate": round(cov[0.5] / n, 4)},
        "coverage_ge_0.75": {"hit": cov[0.75], "rate": round(cov[0.75] / n, 4)},
        "coverage_eq_1.0": {"hit": cov[1.0], "rate": round(cov[1.0] / n, 4)},
        "oracle_best_selected": {"hit": oracle_ok, "rate": round(oracle_ok / n, 4)},
        "details": details,
    }
    (DEV / "p35_dev_method.json").write_text(json.dumps({
        "note": "读侧实验 B：候选级效用打分（3 遍中位数，最高分当选，并列按重排名次）。",
        "meta": {"model": model, "passes": PASSES, "calls": totals["calls"], "errors": totals["errors"],
                 "usage": {"input_tokens": totals["in_tok"], "output_tokens": totals["out_tok"]},
                 "elapsed_s": round(time.perf_counter() - started, 1)},
        "ratings": {q: {l: v for l, v in d.items()} for q, d in ratings.items()},
        "selected": selected,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    (DEV / "p35_dev_eval.json").write_text(json.dumps({
        "note": "候选级效用打分 dev 评估；分数用 p24 修复后历史盲评分。",
        "eval": eval_out,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in eval_out.items() if k != "details"}, ensure_ascii=False, indent=1))
    for q in ["D014", "D033", "D153", "D173"]:
        d = next(x for x in details if x["qid"] == q)
        print(q, "selected", d["selected"], "scores", d["scores"], "oracle", d["oracle"],
              "baseline", d["baseline_choice"], d["baseline_returned"])


if __name__ == "__main__":
    asyncio.run(main())
