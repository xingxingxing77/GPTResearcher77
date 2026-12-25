# -*- coding: utf-8 -*-
"""plan/22 修订 1 探针：平衡版选择器提示词对"无关查询（该拒）"与"判定空返回相关查询（该救）"的区分率。

候选 = 冻结重排分前 5（与产品选择器口径一致）；每条 5 遍多数票（≥2）。
判据：无关 ≥22/24 多数 none 且 缺口空返回 ≥6/8 多数选出 → 采纳平衡版；否则回退（选择器不触发）。
输出：frozen/work/frozen_v6_selector_probe.json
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
from collections import Counter
from pathlib import Path

import httpx

os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
CONCURRENCY = 6
PASSES = 5
TIMEOUT_S = 120.0

SYSTEM_BALANCED = (
    "你是记忆选择器。给定一个用户查询和 5 条候选记忆，判断是否有一条能帮助回答查询。\n"
    "规则：\n"
    "1. 只在候选记忆研究的对象/时间与查询所问一致、且包含与查询所问事实相关的内容（哪怕不完整）时才选它。\n"
    "2. 如果候选只是与查询同一领域，但问的对象/数字/时间是另一回事，选 none。\n"
    "3. 如果五条都选不出，输出 none。\n"
    "4. 只依据候选文字判断，不联网、不猜测候选之外的信息。\n"
    "5. 只输出 JSON，不要输出其他文字。"
)

v6 = json.loads((WORK / "frozen_set_v6.json").read_text(encoding="utf-8"))
v6q = {q["id"]: q for q in v6["queries"]}
scores = json.loads((WORK / "frozen_v6_rerank_scores_k20_10.json").read_text(encoding="utf-8"))
judge = json.loads((WORK / "frozen_v6_judge_result.json").read_text(encoding="utf-8"))
jd = {r["qid"]: r for r in judge["rows"]}
conn = sqlite3.connect("file:" + str(ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded2/mem_v3_expanded2.sqlite3").replace("\\", "/") + "?mode=ro", uri=True)
summary = {r[0][:8]: r[1] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
conn.close()

irrelevant = [q["id"] for q in v6["queries"] if q["label"] == "irrelevant"]
judge_empty_relevant = [r["qid"] for r in judge["rows"] if r["empty"] and r["label"] != "irrelevant"]


def top5(qid):
    sm = scores.get(qid, {}).get("scores", {})
    ordered = [m for m, _ in sorted(sm.items(), key=lambda kv: (-kv[1], kv[0]))][:5]
    q = v6q[qid]["q"]
    labeled_order = sorted(ordered, key=lambda m: hashlib.sha1(f"prod|{q}|{m}".encode("utf-8")).hexdigest())
    labels = ["A", "B", "C", "D", "E"][: len(labeled_order)]
    return q, labels, labeled_order


def load_env():
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^(ARK_API_KEY|ARK_BASE_URL|ARK_GATE_MODEL)=(.*)$", line.strip())
        if m:
            os.environ.setdefault(m.group(1), m.group(2).strip())
    return os.environ["ARK_API_KEY"], os.environ.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding").rstrip("/"), os.environ.get("ARK_GATE_MODEL", "glm-5.3-flash")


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
    return choice if choice in ("A", "B", "C", "D", "E", "none") else None


async def main():
    key, base, model = load_env()
    targets = [(qid, "irrelevant") for qid in irrelevant] + [(qid, "empty_relevant") for qid in judge_empty_relevant]
    sem = asyncio.Semaphore(CONCURRENCY)
    totals = {"calls": 0, "errors": 0}
    started = time.perf_counter()

    async with httpx.AsyncClient(timeout=TIMEOUT_S + 30.0, trust_env=False) as client:
        async def one_call(q, labeled):
            lines = [f"[{lab}] {summary.get(mid, '')}" for lab, mid in labeled]
            user = (f"用户查询：{q}\n\n候选记忆：\n" + "\n".join(lines)
                    + "\n\n只输出 JSON：\n"
                    + '{"choice": "A|B|C|D|E|none", "confidence": "高|中|低", "reason": "一句话说明"}')
            body = {"model": model, "max_tokens": 8192, "temperature": 0.0, "system": SYSTEM_BALANCED,
                    "messages": [{"role": "user", "content": user}]}
            headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
            for attempt in range(2):
                async with sem:
                    try:
                        resp = await client.post(f"{base}/v1/messages", headers=headers, json=body, timeout=TIMEOUT_S)
                    except Exception:
                        if attempt == 0:
                            await asyncio.sleep(3)
                            continue
                        totals["errors"] += 1
                        return None
                if resp.status_code == 200:
                    data = resp.json()
                    text = "".join(b.get("text", "") for b in data.get("content", []) if isinstance(b, dict) and b.get("type") == "text")
                    return parse(text)
                if attempt == 0 and resp.status_code in (429, 500, 502, 503, 529):
                    await asyncio.sleep(5)
                    continue
                totals["errors"] += 1
                return None
            totals["errors"] += 1
            return None

        async def one_query(qid, group):
            q, labels, labeled_order = top5(qid)
            res = await asyncio.gather(*(one_call(q, list(zip(labels, labeled_order))) for _ in range(PASSES)))
            totals["calls"] += PASSES
            votes = [r for r in res if r and r in labels]
            chosen = None
            if votes:
                c, n = Counter(votes).most_common(1)[0]
                if n >= 2:
                    chosen = c
            return qid, group, {"votes": dict(Counter(votes)), "chosen": chosen,
                                 "memory": labeled_order[labels.index(chosen)][:8] if chosen and chosen != "none" else None}

        rows = []
        CHUNK = 6
        for i in range(0, len(targets), CHUNK):
            chunk = targets[i:i + CHUNK]
            outcomes = await asyncio.gather(*(one_query(qid, g) for qid, g in chunk))
            rows.extend(outcomes)
            print(f"[probe] {len(rows)}/{len(targets)} calls={totals['calls']} errors={totals['errors']}", flush=True)

    verdict = {}
    for group_name, want_none in (("irrelevant", True), ("empty_relevant", False)):
        subset = [r for r in rows if r[1] == group_name]
        rescued = sum(1 for _q, _g, r in subset if r["chosen"] not in (None, "none"))
        none_majority = sum(1 for _q, _g, r in subset if r["chosen"] is None or r["chosen"] == "none")
        verdict[group_name] = {"n": len(subset), "rescued": rescued, "none_majority": none_majority}
    gate_irr = verdict["irrelevant"]["none_majority"] >= 22
    gate_gap = verdict["empty_relevant"]["rescued"] >= 6
    out = {
        "note": "plan/22 修订 1 探针：平衡版选择器提示词的区分率（判据：无关 ≥22/24 多数 none 且 缺口空返回 ≥6/8 多数选出）。",
        "verdict": verdict, "gate_irrelevant": gate_irr, "gate_gap": gate_gap, "adopt": bool(gate_irr and gate_gap),
        "meta": {"model": model, "passes": PASSES, "calls": totals["calls"], "errors": totals["errors"],
                 "elapsed_s": round(time.perf_counter() - started, 1)},
        "rows": [{"qid": qid, "group": g, **r} for qid, g, r in rows],
    }
    (WORK / "frozen_v6_selector_probe.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"verdict": verdict, "gate_irrelevant": gate_irr, "gate_gap": gate_gap, "adopt": out["adopt"]}, ensure_ascii=False))
    print("saved -> frozen/work/frozen_v6_selector_probe.json")


if __name__ == "__main__":
    asyncio.run(main())
