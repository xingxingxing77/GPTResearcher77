# -*- coding: utf-8 -*-
"""W1 修订 3 补充轮 v2（p50_g）：定向替换 非法 evidence 槽位 + 不同记忆数缺口槽位。

当前生效状态（四个子批 + r3 替换）的问题：
  1) W013 evidence 为库外编号 → 重写，evidence 取自全卷未占用记忆清单；
  2) 全卷不同记忆数 < 72（拆批丢失全局协调，部分块 evidence 全部落在直接块已占用记忆上）
     → 将按 id 序最前面的 N 个部分查询改写到未占用记忆上（N = 缺口 + 1）。
规则不变：部分查询每条记忆 ≤1 次（替换题 evidence 互不相同且来自未占用清单，天然满足）。
输出：frozen/work/w1_raw_replace_r3b.json（p50_b 按 r3 → r3b 顺序应用，后者按 id 覆盖）。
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
BASE = ROOT / "outputs/评测资产/长期情景记忆/v4"
WORK = BASE / "frozen/work"
FROZEN = BASE / "frozen"
BANK = WORK / "memory_bank_for_generator_v7.json"
REPLACE_FILES = [WORK / "w1_raw_replace_r3.json"]
OUT = WORK / "w1_raw_replace_r3b.json"
TARGET_DISTINCT = 72
ATTEMPT_DEADLINE_S = 1800.0

SUBS = {"1a": ("W001", "W020"), "1b": ("W021", "W040"), "2a": ("W041", "W056"), "2b": ("W057", "W080")}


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
bank = json.loads(BANK.read_text(encoding="utf-8"))["memories"]
bank_ids = {m["memory_id"][:8] for m in bank}

effective = {}
for b in SUBS:
    raw = json.loads((WORK / f"w1_raw_batch{b}.json").read_text(encoding="utf-8"))
    for q in extract_json(raw["response_text"])["queries"]:
        effective[q["id"]] = q
for f in REPLACE_FILES:
    if f.exists():
        for q in json.loads(f.read_text(encoding="utf-8"))["queries"]:
            effective[q["id"]] = q

# 槽位识别
invalid_slots = [q for qid in sorted(effective) for q in [effective[qid]]
                 if q["label"] != "irrelevant" and any(m not in bank_ids for m in q["evidence"])]
used_ids = {m for q in effective.values() if q["label"] != "irrelevant" for m in q["evidence"]}
unused = sorted(bank_ids - used_ids)
need = TARGET_DISTINCT - len(used_ids)
partials = [effective[qid] for qid in sorted(effective) if effective[qid]["label"] == "partial"]
distinct_slots = partials[:need + 1] if need > 0 else []
print(f"非法 evidence 槽位: {[q['id'] for q in invalid_slots]}")
print(f"不同记忆缺口: 当前 {len(used_ids)}，目标 {TARGET_DISTINCT}，改写前 {need + 1 if need > 0 else 0} 个部分槽位: {[q['id'] for q in distinct_slots]}")
print(f"全卷未占用记忆 {len(unused)} 条")

if not invalid_slots and not distinct_slots:
    raise SystemExit("[OK] 无需补充替换（可直接跑 p50_b）")

system = ("你是严谨的记忆检索评测出题员。你只依据给定的记忆摘要出题，evidence 标注必须诚实。"
          "最终只输出一个 JSON 对象，不要输出任何解释文字或 markdown 代码块。")


def call_stream(prompt_text, max_tokens=32768):
    body = {"model": MODEL, "max_tokens": max_tokens, "system": system,
            "messages": [{"role": "user", "content": prompt_text}], "stream": True}
    headers = {"x-api-key": KEY, "anthropic-version": "2023-06-01", "accept": "text/event-stream"}
    text_parts, usage, stop = [], {}, None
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
                        stop = (ev.get("delta") or {}).get("stop_reason") or stop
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
    return "".join(text_parts), usage, stop, None


calls, replacements = [], {}


def run_group(b, slots, extra_rules, check):
    parent = (WORK / f"generation_prompt_w1_batch{b}.md").read_text(encoding="utf-8")
    slot_lines = [f"- {q['id']}（label={q['label']}）：原题「{q['q']}」被替换，重写。" for q in slots]
    prompt_text = (parent + "\n\n## 修订 3 补充轮定向替换任务\n\n只重写以下 "
                   + str(len(slots)) + " 题（" + "、".join(q["id"] for q in slots) + "）：\n"
                   + "\n".join(slot_lines) + "\n\n" + extra_rules
                   + "\n\n只输出被替换题的 JSON：{\"counts\": {...实际条数...}, \"queries\": [只含被替换题]}。")
    for attempt in range(2):
        text, usage, stop, err = call_stream(prompt_text)
        if err is None and stop != "max_tokens" and text:
            data = extract_json(text)
            if data is not None and isinstance(data.get("queries"), list):
                got = {q.get("id") for q in data["queries"]}
                if got == {q["id"] for q in slots} and check(data["queries"]):
                    break
                print(f"[retry] 子批 {b} 第 {attempt+1} 次输出不合规: ids={got}")
        else:
            print(f"[retry] 子批 {b} 第 {attempt+1} 次调用失败: {err}")
        text, usage, stop = None, None, None
        time.sleep(5)
    if text is None:
        raise SystemExit(f"[FAIL] 子批 {b} 补充替换两轮均不合规")
    for q in data["queries"]:
        replacements[q["id"]] = q
    calls.append({"batch": b, "slots": [q["id"] for q in slots],
                  "prompt_sha256": hashlib.sha256(prompt_text.encode("utf-8")).hexdigest(),
                  "response_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                  "stop_reason": stop,
                  "usage": {"input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens")},
                  "response_text": text})


# 组一：非法 evidence 槽位（1a 的 W013）
g1 = [q for q in invalid_slots if q["label"] == "direct_single"]
if g1:
    run_group("1a", g1,
              "重写题的 evidence 必须从这份全卷未占用记忆清单中选恰好 1 条：[" + ", ".join(unused) + "]，"
              "依据其摘要内容出题（单记忆直接：摘要能完整回答）。",
              lambda qs: all(len(q.get("evidence", [])) == 1 and q["evidence"][0] in unused for q in qs))

# 组二：不同记忆数缺口槽位（2a 部分查询）——每题恰好 1 条未占用记忆，互不相同
g2 = distinct_slots
if g2:
    run_group("2a", g2,
              "重写题的 evidence 必须从这份全卷未占用记忆清单中选恰好 1 条：[" + ", ".join(unused) + "]，"
              "依据其摘要内容构造部分回答题（问题合理、摘要只能答一部分，missing 必须诚实）。"
              "各题使用的记忆必须互不相同。",
              lambda qs: (all(len(q.get("evidence", [])) == 1 and q["evidence"][0] in unused for q in qs)
                          and len({q["evidence"][0] for q in qs}) == len(qs)
                          and all(q.get("missing") for q in qs)))

if not calls:
    raise SystemExit("[OK] 无需补充替换")

doc = {
    "note": "plan/26 修订 3 补充轮 v2：非法 evidence 槽位重写 + 不同记忆数缺口槽位改写到未占用记忆",
    "generated_at": datetime.now(timezone.utc).isoformat(),
    "flagged": [{"id": q["id"], "q": q["q"], "evidence": q["evidence"],
                 "reason": "evidence 非法" if q in invalid_slots else "不同记忆数缺口改写"}
                for qs, reason in ((g1, "evidence 非法"), (g2, "不同记忆数缺口改写")) for q in qs],
    "queries": list(replacements.values()),
    "calls": calls,
}
OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"[OK] 补充替换 {len(replacements)} 题 → {OUT.name}")
