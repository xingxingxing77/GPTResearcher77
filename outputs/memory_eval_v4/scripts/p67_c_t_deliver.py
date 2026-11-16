# -*- coding: utf-8 -*-
"""frozen_set_v8 交付层：多记忆返回（top_k=3）。

判定放行 ≥1 条 → 放行记忆按重排序取前 3 条；
判定空返回的相关查询 → 选择器 5 遍多数票选 1 条（同 v4 提示词），按重排名次补足到 3 条；
无多数票 → 重排前 3 条兜底；无关查询只统计误召回。

输出：frozen/work/frozen_v8_t_selector_input.json / _key.json /
      frozen_v8_t_selector_lenient{1..5}_results.json / frozen_v8_t_s3_deliver.json
"""
import asyncio
import hashlib
import io
import json
import os
import re
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import httpx

os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
FROZEN = ROOT / "outputs/memory_eval_v4/frozen"
WORK = FROZEN / "work"
DB = ROOT / "outputs/memory_eval_v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"
MAX_TOKENS = 8192
CONCURRENCY = 6
TIMEOUT_S = 120.0
PASSES = 5
TOP_K = 3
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

v5 = json.loads((WORK / "frozen_set_v8.json").read_text(encoding="utf-8"))
v5q = {q["id"]: q for q in v5["queries"]}
scores = json.loads((WORK / "frozen_v8_rerank_scores_k20_10.json").read_text(encoding="utf-8"))
judge = json.loads((WORK / "frozen_v8_judge_t_final.json").read_text(encoding="utf-8"))
conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
summary = {r["id"][:8]: r["summary"] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
conn.close()

# 封存校验（评估前校验 #2）
sha = hashlib.sha256((WORK / "frozen_set_v8.json").read_bytes()).hexdigest()
expect = json.loads((FROZEN / "frozen_set_v8_manifest.json").read_text(encoding="utf-8"))["sha256"]
assert sha == expect, f"SHA256 mismatch {sha} != {expect}"
print(f"[seal] v5 SHA256 ok {sha[:16]}…")

rank_map = {}
for qid, entry in scores.items():
    ordered = [m for m, _ in sorted(entry.get("scores", {}).items(), key=lambda kv: (-kv[1], kv[0]))]
    rank_map[qid] = {m: i + 1 for i, m in enumerate(ordered)}

# 判定放行 ≥1 的相关查询直接交付前 3；空返回的相关查询走选择器
selector_qids = []
deliver = {}
for row in judge["rows"]:
    qid = row["qid"]
    label = row["label"]
    if row["empty"]:
        if label != "irrelevant":
            selector_qids.append(qid)
        deliver[qid] = {"label": label, "mode": "judge_empty", "delivered": []}
    else:
        approved = row["returned"]
        ordered = [m for m in sorted(approved, key=lambda m: rank_map.get(qid, {}).get(m, 10**9))][:TOP_K]
        deliver[qid] = {
            "label": label,
            "mode": "judge",
            "delivered": [{"memory_id": m, "rerank_rank": rank_map.get(qid, {}).get(m)} for m in ordered],
        }

rows, key = [], []
for qid in selector_qids:
    ordered = [m for m, _ in sorted(scores.get(qid, {}).get("scores", {}).items(), key=lambda kv: (-kv[1], kv[0]))][:5]
    if not ordered:
        continue
    cands = [{"memory_id": m, "rerank_rank": rank_map.get(qid, {}).get(m), "rerank_score": scores[qid]["scores"][m]} for m in ordered]
    cands.sort(key=lambda c: SHA(f"frozenv7|{qid}|{c['memory_id']}"))
    input_cands = []
    for label_, c in zip(["A", "B", "C", "D", "E"], cands):
        input_cands.append({"label": label_, "text": summary.get(c["memory_id"], "")})
        key.append({"qid": qid, "label": label_, "memory_id": c["memory_id"],
                    "rerank_rank": c["rerank_rank"], "rerank_score": c["rerank_score"],
                    "is_evidence": c["memory_id"] in set(v5q[qid].get("evidence") or [])})
    rows.append({"qid": qid, "query": v5q[qid]["q"], "candidates": input_cands})

(WORK / "frozen_v8_t_selector_input.json").write_text(json.dumps({"note": "v7 判定空返回相关查询的选择器输入：A-E 打乱。", "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
(WORK / "frozen_v8_t_selector_key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"[selector] empty relevant {len(rows)} queries × {PASSES} passes")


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
    return {"choice": choice, "confidence": str(obj.get("confidence", "")).strip() or "中",
            "reason": str(obj.get("reason", "")).strip()}


async def call(client, sem, row, model, base, api_key):
    body = {"model": model, "max_tokens": MAX_TOKENS, "temperature": 0.0,
            "system": SYSTEM_LENIENT, "messages": [{"role": "user", "content": user_message(row)}]}
    headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
    for attempt in range(2):
        async with sem:
            try:
                response = await client.post(f"{base}/v1/messages", headers=headers, json=body, timeout=TIMEOUT_S)
            except Exception:
                if attempt == 0:
                    await asyncio.sleep(3)
                    continue
                return None, {"error": "exception"}, {"input_tokens": 0, "output_tokens": 0}
        if response.status_code == 200:
            data = response.json()
            text = "".join(b.get("text", "") for b in data.get("content", []) if isinstance(b, dict) and b.get("type") == "text")
            u = data.get("usage") or {}
            return text, {}, {"input_tokens": u.get("input_tokens") or 0, "output_tokens": u.get("output_tokens") or 0}
        if attempt == 0 and response.status_code in (429, 500, 502, 503, 529):
            await asyncio.sleep(5)
            continue
        return None, {"error": f"HTTP {response.status_code}"}, {"input_tokens": 0, "output_tokens": 0}
    return None, {"error": "unknown"}, {"input_tokens": 0, "output_tokens": 0}


async def run_selector():
    env = load_env()
    api_key = env["ARK_API_KEY"]
    base = env.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding").rstrip("/")
    model = env.get("ARK_GATE_MODEL", "glm-5.3-flash")
    totals = {"calls": 0, "errors": 0}
    all_results = []
    if rows:
        async with httpx.AsyncClient(timeout=TIMEOUT_S + 30.0, trust_env=False) as client:
            for pass_no in range(1, PASSES + 1):
                sem = asyncio.Semaphore(CONCURRENCY)

                async def one(row_):
                    text, err, _u = await call(client, sem, row_, model, base, api_key)
                    totals["calls"] += 1
                    parsed = parse(text)
                    if parsed is None:
                        totals["errors"] += 1
                    return {"qid": row_["qid"], "pass": pass_no,
                            "choice": parsed["choice"] if parsed else None, "error": err.get("error")}

                res = await asyncio.gather(*(one(r) for r in rows))
                all_results.extend(res)
                (WORK / f"frozen_v8_t_selector_lenient{'' if pass_no == 1 else pass_no}_results.json").write_text(
                    json.dumps({"meta": {"pass": pass_no, "variant": "lenient", "model": model}, "rows": res},
                               ensure_ascii=False, indent=1), encoding="utf-8")
                print(f"[selector] pass {pass_no}/{PASSES} errors={totals['errors']}", flush=True)
    return all_results


async def main():
    sel_results = await run_selector()
    by_q = defaultdict(list)
    for r in sel_results:
        if r["choice"]:
            by_q[r["qid"]].append(r["choice"])
    for row in rows:
        qid = row["qid"]
        cs = [c for c in by_q.get(qid, []) if c in ("A", "B", "C", "D", "E")]
        mode = None
        chosen = None
        if cs:
            choice, n_votes = Counter(cs).most_common(1)[0]
            if n_votes >= 2:
                chosen = choice
                mode = "selector_majority"
        if chosen is None:
            # 兜底：重排前 3 条（同 v4 top3 fallback）
            ordered = [m for m, _ in sorted(scores.get(qid, {}).get("scores", {}).items(), key=lambda kv: (-kv[1], kv[0]))][:TOP_K]
            deliver[qid] = {"label": deliver[qid]["label"], "mode": "top3_fallback",
                            "delivered": [{"memory_id": m, "rerank_rank": rank_map.get(qid, {}).get(m)} for m in ordered]}
        else:
            kmap_full = {(k["qid"], k["label"]): k for k in key}
            by_label = {k["label"]: k["memory_id"] for k in key if k["qid"] == qid}
            ordered_labels = sorted(by_label, key=lambda l: kmap_full[(qid, l)]["rerank_rank"])
            picked = [by_label[chosen]]
            for label_ in ordered_labels:
                if len(picked) >= TOP_K:
                    break
                mid = by_label[label_]
                if mid not in picked:
                    picked.append(mid)
            deliver[qid] = {"label": deliver[qid]["label"], "mode": mode,
                            "delivered": [{"memory_id": m, "rerank_rank": rank_map.get(qid, {}).get(m)} for m in picked]}
    out = {
        "note": f"v8 交付层：多记忆返回 top_k={TOP_K}（判定放行按重排序取前 {TOP_K} 条；空返回相关查询走选择器多数票+补足/top3 兜底）。",
        "meta": {"top_k": TOP_K, "token_budget_equivalent": 2000, "selector_passes": PASSES},
        "rows": {qid: deliver[qid] for qid in sorted(deliver)},
    }
    (WORK / "frozen_v8_t_s3_deliver.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    modes = Counter(v["mode"] for v in deliver.values())
    n_delivered = sum(1 for v in deliver.values() if v["delivered"])
    print("[done] deliver modes:", dict(modes), "queries with returns:", n_delivered)


if __name__ == "__main__":
    asyncio.run(main())
