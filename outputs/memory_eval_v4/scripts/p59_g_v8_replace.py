# -*- coding: utf-8 -*-
"""plan/27 §2.4 修订机制：v8 校验打回后的槽位定向替换（按批次分组，一轮一次调用）。

输入：frozen/work/w8_validation_problems.json（p59_d 生成）
输出：frozen/work/w8_raw_replace_r{1,2}.json（p59_d 重跑时按 id 覆盖）
用法：python -I p59_g_v8_replace.py <1|2>
"""
import hashlib
import io
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"

import httpx

ROOT = Path(r"E:\GPT Researcher")
WORK = ROOT / "outputs/memory_eval_v4/frozen/work"
BANK = WORK / "memory_bank_for_generator_v8.json"
ALLOC = WORK / "v8_memory_allocation.json"
PROBLEMS = WORK / "w8_validation_problems.json"

ROUND = sys.argv[1] if len(sys.argv) > 1 else ""
if ROUND not in ("1", "2"):
    raise SystemExit("用法: python -I p59_g_v8_replace.py <1|2>")
OUT = WORK / f"w8_raw_replace_r{ROUND}.json"
if OUT.exists():
    raise SystemExit(f"{OUT.name} 已存在，不覆盖")

alloc = json.loads(ALLOC.read_text(encoding="utf-8"))
bank = json.loads(BANK.read_text(encoding="utf-8"))["memories"]
bank_by_id = {m["memory_id"]: m for m in bank}
probs = json.loads(PROBLEMS.read_text(encoding="utf-8"))["problems"]

# 当前全卷查询（用于避开）
current = {}
for batch in alloc["batches"]:
    p = WORK / f"w8_raw_{batch}.json"
    if not p.exists():
        continue
    text = json.loads(p.read_text(encoding="utf-8")).get("response_text", "")
    s, e = text.find("{"), text.rfind("}")
    try:
        for q in json.loads(text[s:e + 1]).get("queries", []):
            current[q["id"]] = q
    except Exception:
        continue

by_batch = defaultdict(list)
for p in probs:
    qid = p.get("qid")
    if not qid or qid not in current:
        continue
    if p["reason"].startswith("与 ") and "近重复" in p["reason"]:
        by_batch[current[qid]["_batch"] if "_batch" in current[qid] else ""].append(qid)
    else:
        by_batch[""].append(qid)
# _batch 不在原始响应里，按 id 区间定位批次
def batch_of(qid):
    for b, spec in alloc["batches"].items():
        lo, hi = spec["id_range"]
        if lo <= qid <= hi:
            return b
    return None
grouped = defaultdict(set)
for batch, qids in by_batch.items():
    for qid in qids:
        b = batch or batch_of(qid)
        if b:
            grouped[b].add(qid)
if not grouped:
    print("没有可替换的槽位（problems 里无有效 qid）")
    sys.exit(0)


def load_key():
    if os.environ.get("ARK_API_KEY"):
        return (os.environ["ARK_API_KEY"],
                os.environ.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding"),
                os.environ.get("ARK_GATE_MODEL", "glm-5.3-flash"))
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^(ARK_API_KEY|ARK_BASE_URL|ARK_GATE_MODEL)=(.*)$", line.strip())
        if m:
            os.environ.setdefault(m.group(1), m.group(2).strip())
    return (os.environ["ARK_API_KEY"],
            os.environ.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding"),
            os.environ.get("ARK_GATE_MODEL", "glm-5.3-flash"))


KEY, BASE, MODEL = load_key()

LABEL_RULES = {
    "direct_single": "每条问题是单记忆直接查询：evidence 恰好 1 条，且该记忆能完整回答；本批 40 条各用一条不同记忆。",
    "direct_double": "每条问题是双记忆直接查询：evidence 恰好 2 条不同记忆，两个事实缺一不可；同一对记忆只能出现一次。",
    "partial": "每条问题是部分查询：evidence 1–2 条，必须带 missing 字段写明库里缺什么；每条 allowed 记忆在本批最多出现 1 次。",
    "irrelevant": "每条问题是无关查询：evidence 为空数组 []，带 layer 字段；问题必须自然但整个库都答不了。",
}
LAYER_MEAN = {
    "L1": "问其他领域/其他实体的具体数字（库里没有该对象）",
    "L2": "把两个库内主题硬组合、库里没有交叉结论",
    "L3": "时间错位（问旧年份或未来年份，库里只有别的年份）",
    "L4": "不存在/未发布的产品、不可核实的预测",
}

avoid_lines = []
for qid in sorted(current):
    avoid_lines.append(f"- {qid}: {current[qid].get('q', '')}")
avoid_text = "\n".join(avoid_lines)

all_replacements = []
for batch, qid_set in sorted(grouped.items()):
    spec = alloc["batches"][batch]
    label = spec["label"]
    slots = []
    usage = {}
    for qid, cur in current.items():
        if qid in qid_set or batch_of(qid) != batch:
            continue
        for m in cur.get("evidence", []):
            usage[m] = usage.get(m, 0) + 1
    unused = [m for m in spec["allowed"] if usage.get(m, 0) == 0]
    need = 2 if label == "direct_double" else (1 if label == "direct_single" else 2)
    for qid in sorted(qid_set):
        cur = current.get(qid, {})
        slots.append({"id": qid, "q": cur.get("q", ""), "evidence": cur.get("evidence", []),
                      "must_pick_from_unused": unused[:], "must_pick_count": min(need, len(unused))})
    reasons = [p for p in probs if p.get("qid") in qid_set]
    layer_note = ""
    if label == "irrelevant":
        layer_note = f"\n本批 layer 固定为 {spec.get('layer')}（{LAYER_MEAN.get(spec.get('layer'), '')}）。"
    prompt = f"""# v8 出题定向替换（第 {ROUND} 轮，子批 {batch}）

下面 {len(slots)} 个槽位在机械校验中被判不合格（原因见后）。请为每个槽位**重写一条新查询**，保留原 id、label、批次归属，严格遵守本批规则；新查询不得与当前全卷任何一条查询语义重复或措辞近似。

本批规则：{LABEL_RULES[label]}{layer_note}

本批 allowed 记忆（evidence 只能从中选）：
{json.dumps(spec['allowed'], ensure_ascii=False)}

待替换槽位（原题 + 打回原因 + 本批未使用记忆）：
{json.dumps([{**s, 'reason': next((p['reason'] for p in reasons if p.get('qid') == s['id']), '')} for s in slots], ensure_ascii=False, indent=1)}

硬规则：槽位里的 `must_pick_from_unused` 是本批其他题尚未使用的 allowed 记忆；该槽位的 evidence 必须从该列表里选 `must_pick_count` 条（列表不足时全选），不得改用其他已占用记忆。

allowed 记忆摘要（只列这些）：
{json.dumps({m: {'own_query': bank_by_id[m]['own_query'], 'summary': bank_by_id[m]['summary']} for m in spec['allowed']}, ensure_ascii=False)}

当前全卷已有查询（新题必须避开，语义与措辞都不能近似）：
{avoid_text[:70000]}

## 输出
只输出一个 JSON 对象，不要解释、不要 markdown 代码块：
{{"queries": [{{"id": "Zxxx", "theme": "Z01", "label": "{label}", "evidence": [...], "q": "……"{', "missing": "……"' if label == 'partial' else ''}{', "layer": "' + str(spec.get('layer')) + '"' if label == 'irrelevant' else ''}}}]}}
必须覆盖全部 {len(slots)} 个槽位，id 一一对应。
"""
    body = {"model": MODEL, "max_tokens": 32768, "system": "你是严谨的评测出题员，只输出 JSON。",
            "messages": [{"role": "user", "content": prompt}], "stream": True}
    headers = {"x-api-key": KEY, "anthropic-version": "2023-06-01", "accept": "text/event-stream"}
    text_parts, stop = [], None
    t0 = time.time()
    err = None
    try:
        with httpx.Client(trust_env=False, timeout=httpx.Timeout(60.0, read=300.0, write=60.0)) as client:
            with client.stream("POST", f"{BASE}/v1/messages", headers=headers, json=body) as resp:
                if resp.status_code != 200:
                    err = f"http {resp.status_code}: {resp.read().decode('utf-8', 'replace')[:200]}"
                else:
                    for line in resp.iter_lines():
                        if time.time() - t0 > 1800:
                            err = "deadline"
                            break
                        if not line or not line.startswith("data:"):
                            continue
                        payload = line[5:].strip()
                        if payload == "[DONE]":
                            break
                        try:
                            ev = json.loads(payload)
                        except Exception:
                            continue
                        if ev.get("type") == "content_block_delta":
                            d = ev.get("delta") or {}
                            if d.get("type") == "text_delta":
                                text_parts.append(d.get("text", ""))
                        elif ev.get("type") == "message_delta":
                            stop = (ev.get("delta") or {}).get("stop_reason") or stop
    except Exception as ex:
        err = f"{type(ex).__name__}: {str(ex)[:200]}"
    text = "".join(text_parts)
    if err or stop == "max_tokens":
        raise SystemExit(f"[FAIL] 批次 {batch} 替换调用失败: {err or 'max_tokens'}")
    s, e = text.find("{"), text.rfind("}")
    if s < 0:
        raise SystemExit(f"[FAIL] 批次 {batch} 响应无 JSON")
    data = json.loads(text[s:e + 1])
    got = data.get("queries", [])
    got_ids = {q.get("id") for q in got}
    if got_ids != qid_set:
        raise SystemExit(f"[FAIL] 批次 {batch} 替换覆盖不全: 期望 {sorted(qid_set)} 实得 {sorted(got_ids)}")
    all_replacements.extend(got)
    print(f"[replace] {batch}: {len(got)} 条")

OUT.write_text(json.dumps({
    "round": int(ROUND), "generated_at": datetime.now(timezone.utc).isoformat(),
    "model": MODEL, "queries": all_replacements,
    "prompt_inputs": {"alloc_sha256": hashlib.sha256(ALLOC.read_bytes()).hexdigest(),
                      "problems_sha256": hashlib.sha256(PROBLEMS.read_bytes()).hexdigest()},
}, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"[done] 替换 {len(all_replacements)} 条 -> {OUT.name}，请重跑 p59_d 校验")
