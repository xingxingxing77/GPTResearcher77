# -*- coding: utf-8 -*-
"""W1 修订 3 定向替换（plan/26）：自动识别近重复命中槽位 → 按子批分组重生成 → 写替换文件。

- 命中识别：与 p50_b 相同的连续 3 字重叠率 ≥0.5 检查（对四个子批原始输出）。
- 替换调用：所属子批父提示词 + 替换任务段（列出被替换题与碰撞历史题原文；替换题不得占用本子批其他题的记忆编号）。
- 输出：frozen/work/w1_raw_replace_r3.json = {"queries": [替换题], "calls": [调用记录], "flagged": [...]}。
- 校验（构成/近重复）由 p50_b 在应用替换后统一执行；本脚本只做形态校验（id/label/evidence 数）。
"""
import asyncio
import hashlib
import io
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"

import httpx

ROOT = Path(r"E:\GPT Researcher")
BASE = ROOT / "outputs/memory_eval_v4"
WORK = BASE / "frozen/work"
FROZEN = BASE / "frozen"
BANK = WORK / "memory_bank_for_generator_v7.json"
OUT = WORK / "w1_raw_replace_r3.json"
ATTEMPT_DEADLINE_S = 1800.0

HISTORICAL = [
    FROZEN / "frozen_set_v1.json", FROZEN / "frozen_set_v2.json",
    WORK / "frozen_set_v5.json", WORK / "frozen_set_v6.json", WORK / "frozen_set_v7.json",
    BASE / "dev/dev_set_v2.json",
]
SUBS = {"1a": ("W001", "W020"), "1b": ("W021", "W040"), "2a": ("W041", "W056"), "2b": ("W057", "W080")}
EVID_RULE = {"1a": 1, "1b": 2, "2a": None, "2b": 0}  # 每题 evidence 数约束（2a 为 1–2）


def norm(s):
    return re.sub(r"\s+", "", s).lower()


def ngrams(s, n=3):
    return {s[i:i + n] for i in range(max(0, len(s) - n + 1))} if len(s) >= n else {s}


def extract_json(text):
    t = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", text.strip())
    s, e = t.find("{"), t.rfind("}")
    if s < 0 or e <= s:
        return None
    try:
        return json.loads(t[s:e + 1])
    except Exception:
        return None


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


KEY, BASEURL, MODEL = load_key()

hist = {}
for p in HISTORICAL:
    if p.exists():
        d = json.loads(p.read_text(encoding="utf-8"))
        for q in d["queries"]:
            hist[f"{p.stem}:{q['id']}"] = norm(q["q"])
hist_grams = {k: ngrams(v) for k, v in hist.items()}

# 1) 识别命中槽位
sub_queries = {}
flagged = {}  # batch -> [(q, ref, ratio)]
for b, (lo, hi) in SUBS.items():
    raw = json.loads((WORK / f"w1_raw_batch{b}.json").read_text(encoding="utf-8"))
    data = extract_json(raw.get("response_text", ""))
    qs = data["queries"]
    sub_queries[b] = {q["id"]: q for q in qs}
    for q in qs:
        g = ngrams(norm(q["q"]))
        best = None
        for k, hg in hist_grams.items():
            inter, union = len(g & hg), len(g | hg)
            if union and inter / union >= 0.5 and (best is None or inter / union > best[2]):
                best = (k, hist[k], inter / union)
        if best:
            flagged.setdefault(b, []).append((q, best[0], best[1], best[2]))

total_flagged = sum(len(v) for v in flagged.values())
if not total_flagged:
    raise SystemExit("[OK] 无命中槽位，无需替换（可直接跑 p50_b）")
print("命中槽位:", {b: [(q['id'], k, round(r, 2)) for q, k, _, r in v] for b, v in flagged.items()})

system = ("你是严谨的记忆检索评测出题员。你只依据给定的记忆摘要出题，evidence 标注必须诚实。"
          "最终只输出一个 JSON 对象，不要输出任何解释文字或 markdown 代码块。")


def call_stream(prompt_text, max_tokens=16384):
    body = {"model": MODEL, "max_tokens": max_tokens, "system": system,
            "messages": [{"role": "user", "content": prompt_text}], "stream": True}
    headers = {"x-api-key": KEY, "anthropic-version": "2023-06-01", "accept": "text/event-stream"}
    text_parts, usage, stop_reason = [], {}, None
    t0 = time.time()
    try:
        with httpx.Client(trust_env=False,
                          timeout=httpx.Timeout(60.0, read=300.0, write=60.0, pool=60.0)) as client:
            with client.stream("POST", f"{BASEURL}/v1/messages", headers=headers, json=body) as resp:
                if resp.status_code != 200:
                    return None, None, None, f"http {resp.status_code}: {resp.read().decode('utf-8', 'replace')[:200]}"
                for line in resp.iter_lines():
                    if time.time() - t0 > ATTEMPT_DEADLINE_S:
                        return None, None, None, "attempt deadline exceeded"
                    if not line or not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        ev = json.loads(payload)
                    except Exception:
                        continue
                    et = ev.get("type")
                    if et == "content_block_delta":
                        d = ev.get("delta") or {}
                        if d.get("type") == "text_delta":
                            text_parts.append(d.get("text", ""))
                    elif et == "message_delta":
                        stop_reason = (ev.get("delta") or {}).get("stop_reason") or stop_reason
                        u = ev.get("usage") or {}
                        if u.get("output_tokens"):
                            usage["output_tokens"] = u["output_tokens"]
                    elif et == "message_start":
                        u = ((ev.get("message") or {}).get("usage") or {})
                        if u.get("input_tokens"):
                            usage["input_tokens"] = u["input_tokens"]
                    elif et == "error":
                        return None, None, None, f"stream error: {str(ev)[:300]}"
    except Exception as e:
        return None, None, None, f"{type(e).__name__}: {str(e)[:200]}"
    return "".join(text_parts), usage, stop_reason, None


calls, replacements = [], {}
for b, items in flagged.items():
    parent = (WORK / f"generation_prompt_w1_batch{b}.md").read_text(encoding="utf-8")
    used_evidence = sorted({m for q in sub_queries[b].values() for m in q.get("evidence", [])})
    slot_lines = []
    avoid_lines = []
    for q, ref, ref_text, ratio in items:
        slot_lines.append(f"- {q['id']}（label={q['label']}）：原题「{q['q']}」与 {ref} 重叠率 {ratio:.2f}，重写它。")
        avoid_lines.append(f"- {ref}「{ref_text}」")
    ids_list = "、".join(q["id"] for q, *_ in items)
    counts_parts = []
    for q, *_ in items:
        counts_parts.append('"%s": 1' % q["label"])
    counts_json = "{" + ", ".join(counts_parts) + "}"
    rep_section = (
        f"\n\n## 修订 3 定向替换任务\n\n"
        f"上一轮生成的以下题目与既有题库重复，现在只重写这 {len(items)} 题（{ids_list}）：\n"
        + "\n".join(slot_lines) + "\n\n"
        "以下既有题目**不得重复、也不得出与它们近似的题**：\n" + "\n".join(avoid_lines) + "\n\n"
        f"重写题必须满足本提示词的全部规则与质量红线，且不得使用这些已被本批其他题占用的记忆编号：{used_evidence}。\n"
        f"只输出被替换题的 JSON：{{\"counts\": {counts_json}, "
        f"\"queries\": [只含这 {len(items)} 题]}}。"
    )
    prompt_text = parent + rep_section
    text, usage, stop, err = None, None, None, None
    for attempt in range(2):
        text, usage, stop, err = call_stream(prompt_text)
        if err is None and stop != "max_tokens" and text:
            break
        time.sleep(5)
    if err or not text:
        raise SystemExit(f"[FAIL] 子批 {b} 替换调用失败: {err}")
    data = extract_json(text)
    if data is None or not isinstance(data.get("queries"), list) or len(data["queries"]) != len(items):
        raise SystemExit(f"[FAIL] 子批 {b} 替换输出不合规")
    expect_ids = {q["id"] for q, *_ in items}
    got_ids = {q.get("id") for q in data["queries"]}
    if got_ids != expect_ids:
        raise SystemExit(f"[FAIL] 子批 {b} 替换题编号不符: {got_ids} != {expect_ids}")
    for q in data["queries"]:
        n_ev = EVID_RULE[b]
        ev = q.get("evidence")
        if b == "2a":
            if not (isinstance(ev, list) and 1 <= len(ev) <= 2):
                raise SystemExit(f"[FAIL] 替换题 {q['id']} evidence 数不合规")
        elif not (isinstance(ev, list) and len(ev) == n_ev):
            raise SystemExit(f"[FAIL] 替换题 {q['id']} evidence 数不合规（应为 {n_ev}）")
        if b == "2a" and not q.get("missing"):
            raise SystemExit(f"[FAIL] 替换题 {q['id']} 缺 missing")
        replacements[q["id"]] = q
    calls.append({"batch": b, "prompt_sha256": hashlib.sha256(prompt_text.encode('utf-8')).hexdigest(),
                  "response_sha256": hashlib.sha256(text.encode('utf-8')).hexdigest(),
                  "stop_reason": stop,
                  "usage": {"input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens")},
                  "response_text": text})

doc = {
    "note": "plan/26 修订 3 定向替换：只含被替换槽位；p50_b 应用后统一校验",
    "generated_at": datetime.now(timezone.utc).isoformat(),
    "flagged": [{"batch": b, "id": q["id"], "label": q["label"], "original_q": q["q"],
                 "collided_with": k, "ratio": round(r, 4)} for b, v in flagged.items() for q, k, _, r in v],
    "queries": list(replacements.values()),
    "calls": calls,
}
OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"[OK] 替换 {len(replacements)} 题 → {OUT.name}")
