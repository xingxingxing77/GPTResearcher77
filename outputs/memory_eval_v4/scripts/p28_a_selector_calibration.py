# -*- coding: utf-8 -*-
"""第2步读侧实验 A：选择器提示词校准（原集合 45 条空返回查询）。

基线：p24_s3_fixed12_detail 的宽松选择器 5 遍多数投票 + top3 兜底（报告 24）。
干预：把“选最相关”改成“选含具体事实/数字/条件的最佳部分回答；排除与前提冲突的说法”。
评分：全部候选用 p24_empty225_final_scores_after_fix 的历史盲评分，不新评、不改记忆。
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
CONCURRENCY = 6
TIMEOUT_S = 120.0
PASSES = 5
SHA = lambda s: hashlib.sha1(s.encode("utf-8")).hexdigest()

SYSTEM_CALIBRATED = (
    "你是记忆选择器。给定一个用户查询和 5 条候选记忆，请选出对回答查询最有价值的一条。\n"
    "判断标准（按优先级）：\n"
    "1. 候选是否包含回答查询所需的具体事实、数字、条件或结论，即使不完整也算有用；只谈话题背景、没有具体答案的候选排后面。\n"
    "2. 如果候选明确说明“语料没有 X/未提供具体数据”，但给出了相关的已知事实，它仍然可能是最好的部分回答；不要因为它承认缺失就排除它。\n"
    "3. 如果候选包含与查询前提或常识冲突的说法（例如把 bi-encoder 说成 cross-encoder），不选它。\n"
    "4. 比较候选时，看谁最直接命中查询的关键实体、指标和时间范围，而不是谁的话题最像。\n"
    "5. 只有五条都完全无关或都含冲突说法时才选 none。\n"
    "只输出 JSON：{\"choice\": \"A|B|C|D|E|none\", \"confidence\": \"高|中|低\", \"reason\": \"一句话说明\"}"
)

inp = json.loads((DEV / "p18_t_selector_input.json").read_text(encoding="utf-8"))
rows = inp["rows"]
key = json.loads((DEV / "p18_t_selector_key.json").read_text(encoding="utf-8"))
kmap = {(k["qid"], k["label"]): k for k in key}
after = {}
for r in json.loads((DEV / "p24_empty225_final_scores_after_fix.json").read_text(encoding="utf-8"))["rows"]:
    after[(r["qid"], r["entry_id"])] = float(r["final_score"])
baseline = json.loads((DEV / "p24_s3_fixed12_detail.json").read_text(encoding="utf-8"))["rows"]

# 每个查询的候选分数（用 after-fix 分；key 的 final_score 是修复前旧分，不能用）
cand_scores = {}
for qid in {r["qid"] for r in rows}:
    cand_scores[qid] = {}
    for k in key:
        if k["qid"] != qid:
            continue
        s = after.get((qid, k["entry_id"]))
        cand_scores[qid][k["label"]] = s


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


async def call(client, sem, row, model, base, api_key):
    body = {"model": model, "max_tokens": MAX_TOKENS, "temperature": 0.0,
            "system": SYSTEM_CALIBRATED, "messages": [{"role": "user", "content": user_message(row)}]}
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


def evaluate(selected_labels, candidate_scores, baseline_rows):
    """selected_labels: qid -> list[label]；返回指标与逐查询对照。"""
    details = []
    cov = {0.5: 0, 0.75: 0, 1.0: 0}
    usable = total = 0
    empty = 0
    oracle_ok = 0
    for qid, labels in selected_labels.items():
        ss = [candidate_scores[qid][l] for l in labels if candidate_scores[qid].get(l) is not None]
        mx = max(ss) if ss else None
        for th in cov:
            if mx is not None and mx >= th:
                cov[th] += 1
        if not ss:
            empty += 1
        for s in ss:
            total += 1
            if s >= 0.5:
                usable += 1
        oracle = max((s for s in candidate_scores[qid].values() if s is not None), default=None)
        if mx is not None and oracle is not None and mx == oracle:
            oracle_ok += 1
        b = baseline_rows.get(qid, {})
        details.append({"qid": qid, "selected": labels, "max": mx, "oracle": oracle,
                        "baseline_choice": b.get("majority_choice"),
                        "baseline_returned": b.get("returned"),
                        "baseline_best": b.get("best_in_top5"),
                        "scores": {l: candidate_scores[qid].get(l) for l in labels}})
    n = len(selected_labels)
    return {
        "queries": n,
        "coverage_ge_0.5": {"hit": cov[0.5], "rate": round(cov[0.5] / n, 4)},
        "coverage_ge_0.75": {"hit": cov[0.75], "rate": round(cov[0.75] / n, 4)},
        "coverage_eq_1.0": {"hit": cov[1.0], "rate": round(cov[1.0] / n, 4)},
        "entry_available_rate": round(usable / total, 4) if total else None,
        "entries": total,
        "empty": empty,
        "oracle_best_selected": {"hit": oracle_ok, "rate": round(oracle_ok / n, 4)},
        "details": details,
    }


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
                labels = {c["label"] for c in row["candidates"]}
                text, err, usage = await call(client, sem, row, model, base, api_key)
                totals["calls"] += 1
                totals["in_tok"] += usage["input_tokens"]
                totals["out_tok"] += usage["output_tokens"]
                parsed = parse(text, labels)
                if parsed is None:
                    totals["errors"] += 1
                return {"qid": row["qid"], "pass": pass_no,
                        "choice": parsed["choice"] if parsed else None,
                        "confidence": parsed["confidence"] if parsed else None,
                        "reason": parsed["reason"] if parsed else None,
                        "error": err.get("error")}

            res = await asyncio.gather(*(one(row) for row in rows))
            all_results.extend(res)
            (DEV / f"p28_selector_calib_p{pass_no}.json").write_text(
                json.dumps({"meta": {"pass": pass_no}, "rows": res}, ensure_ascii=False, indent=1),
                encoding="utf-8")
            print(f"[calib] pass {pass_no}/{PASSES} calls={totals['calls']} errors={totals['errors']}",
                  flush=True)

    # 合并 5 遍：多数票；无多数则 top3 按 rerank_rank
    by_q = defaultdict(list)
    for r in all_results:
        if r["choice"]:
            by_q[r["qid"]].append(r["choice"])
    selected = {}
    modes = {}
    for row in rows:
        qid = row["qid"]
        labels = {c["label"] for c in row["candidates"]}
        cs = [c for c in by_q.get(qid, []) if c in labels]
        choice = None
        if cs:
            c, n = Counter(cs).most_common(1)[0]
            choice = c if n >= 2 else None
        if choice:
            selected[qid] = [choice]
            modes[qid] = "majority"
        else:
            ranked = sorted(labels, key=lambda l: kmap[(qid, l)]["rerank_rank"])[:3]
            selected[qid] = ranked
            modes[qid] = "top3_fallback"

    # 基线：p24_s3_fixed12_detail 的 returned 分数
    base_selected = {}
    for qid, b in baseline.items():
        ret = b.get("returned") or []
        base_selected[qid] = [{"memory_id": x["memory_id"], "score": float(x["final_score"])} for x in ret]

    new_eval = evaluate(selected, cand_scores, baseline)
    # 基线指标：直接用 45 条 s3 returned 的分数
    base_cov = {0.5: 0, 0.75: 0, 1.0: 0}
    base_usable = base_total = base_empty = 0
    for qid, ret in base_selected.items():
        ss = [x["score"] for x in ret]
        mx = max(ss) if ss else None
        for th in base_cov:
            if mx is not None and mx >= th:
                base_cov[th] += 1
        if not ss:
            base_empty += 1
        for s in ss:
            base_total += 1
            if s >= 0.5:
                base_usable += 1
    n = len(rows)
    base_eval = {
        "queries": n,
        "coverage_ge_0.5": {"hit": base_cov[0.5], "rate": round(base_cov[0.5] / n, 4)},
        "coverage_ge_0.75": {"hit": base_cov[0.75], "rate": round(base_cov[0.75] / n, 4)},
        "coverage_eq_1.0": {"hit": base_cov[1.0], "rate": round(base_cov[1.0] / n, 4)},
        "entry_available_rate": round(base_usable / base_total, 4) if base_total else None,
        "entries": base_total,
        "empty": base_empty,
    }
    (DEV / "p28_selector_calib_s3.json").write_text(json.dumps({
        "note": "第2步读侧实验A：选择器校准（45 条原集合空返回查询，新提示词 5 遍多数投票+top3 兜底）。",
        "meta": {"model": model, "passes": PASSES, "concurrency": CONCURRENCY,
                 "calls": totals["calls"], "errors": totals["errors"],
                 "usage": {"input_tokens": totals["in_tok"], "output_tokens": totals["out_tok"]},
                 "elapsed_s": round(time.perf_counter() - started, 1)},
        "rows": [{"qid": q, "mode": modes[q], "selected": selected[q],
                  "scores": {l: cand_scores[q].get(l) for l in selected[q]}} for q in sorted(selected)],
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    (DEV / "p28_selector_calib_eval.json").write_text(json.dumps({
        "note": "第2步读侧实验A评价：新提示词 vs 报告24基线；分数用 p24 修复后历史盲评分。",
        "baseline": base_eval, "calibrated": new_eval,
        "targets": {q: [d for d in new_eval["details"] if d["qid"] == q][0] for q in ["D014", "D033", "D153", "D173"]},
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"baseline": base_eval, "calibrated": {k: v for k, v in new_eval.items() if k != "details"}},
                     ensure_ascii=False, indent=1))
    print("targets:")
    for q in ["D014", "D033", "D153", "D173"]:
        d = [x for x in new_eval["details"] if x["qid"] == q][0]
        print(" ", q, "selected", d["selected"], "scores", d["scores"], "oracle", d["oracle"],
              "baseline", d["baseline_choice"], d["baseline_returned"])


if __name__ == "__main__":
    asyncio.run(main())
