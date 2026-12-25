# -*- coding: utf-8 -*-
"""W1 修订 3 补充轮 v3（p50_h）：凑足全卷不同记忆数 ≥72。

当前生效状态（四个子批 + r3 + r3b）下不同记忆数 64：直接块 52（1a 与 1b 两个子批间撞了
8 条记忆）+ 部分块新增 12。本轮：
  1) 1a 与 1b 重叠的记忆（8 条）→ 重写占用它们的 1a 单记忆题，evidence 改到未占用记忆；
  2) 剩余 4 个部分查询（W053–W056）→ 同样改写到未占用记忆。
两组的候选清单各取未占用记忆的前/后半，构造上不可能跨组碰撞；组内要求互不相同。
输出：frozen/work/w1_raw_replace_r3c.json（p50_b 按 r3 → r3b → r3c 顺序应用）。
"""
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
REPLACE_FILES = [WORK / "w1_raw_replace_r3.json", WORK / "w1_raw_replace_r3b.json"]
OUT = WORK / "w1_raw_replace_r3c.json"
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
sub_of = {}
for b in SUBS:
    raw = json.loads((WORK / f"w1_raw_batch{b}.json").read_text(encoding="utf-8"))
    for q in extract_json(raw["response_text"])["queries"]:
        effective[q["id"]] = q
        sub_of[q["id"]] = b
for f in REPLACE_FILES:
    if f.exists():
        for q in json.loads(f.read_text(encoding="utf-8"))["queries"]:
            effective[q["id"]] = q
            sub_of[q["id"]] = "r3b" if q["id"].startswith("W04") or q["id"].startswith("W05") else sub_of.get(q["id"], "r3")

used_ids = {m for q in effective.values() if q["label"] != "irrelevant" for m in q["evidence"]}
unused = sorted(bank_ids - used_ids)
m1a = {m for qid in sorted(effective) if sub_of[qid] == "1a" for m in effective[qid]["evidence"]}
m1b = {m for qid in sorted(effective) if sub_of[qid] == "1b" for m in effective[qid]["evidence"]}
overlap = m1a & m1b
slots_1a = [effective[qid] for qid in sorted(effective)
            if sub_of[qid] == "1a" and set(effective[qid]["evidence"]) & overlap]
slots_partial = [effective[qid] for qid in sorted(effective)
                 if effective[qid]["label"] == "partial" and sub_of[qid] == "2a"]
print(f"1a/1b 重叠记忆 {len(overlap)} 条 → 重写 1a 槽位 {[q['id'] for q in slots_1a]}")
print(f"剩余部分槽位: {[q['id'] for q in slots_partial]}")
print(f"当前不同记忆 {len(used_ids)}，未占用 {len(unused)}；本轮新增上限 {len(slots_1a) + len(slots_partial)}")

if len(used_ids) + len(slots_1a) + len(slots_partial) < TARGET_DISTINCT:
    print("[WARN] 本轮全部改写后仍可能不足 72，需人工评估")

if not slots_1a and not slots_partial:
    raise SystemExit("[OK] 无需补充替换")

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
half = (len(unused) + 1) // 2


def run_group(b, slots, pool, extra):
    parent = (WORK / f"generation_prompt_w1_batch{b}.md").read_text(encoding="utf-8")
    slot_lines = [f"- {q['id']}（label={q['label']}）：原题「{q['q']}」被替换，重写。" for q in slots]
    prompt_text = (parent + "\n\n## 修订 3 补充轮定向替换任务\n\n只重写以下 "
                   + str(len(slots)) + " 题（" + "、".join(q["id"] for q in slots) + "）：\n"
                   + "\n".join(slot_lines) + "\n\n" + extra
                   + "\n\n只输出被替换题的 JSON：{\"counts\": {...实际条数...}, \"queries\": [只含被替换题]}。")
    data = None
    for attempt in range(2):
        text, usage, stop, err = call_stream(prompt_text)
        if err is None and stop != "max_tokens" and text:
            data = extract_json(text)
            if data is not None and isinstance(data.get("queries"), list):
                got = {q.get("id") for q in data["queries"]}
                evs = [m for q in data["queries"] for m in q.get("evidence", [])]
                if got == {q["id"] for q in slots} and len(evs) == len(slots) \
                        and all(m in pool for m in evs) and len(set(evs)) == len(evs):
                    break
                print(f"[retry] 子批 {b} 第 {attempt+1} 次输出不合规")
        else:
            print(f"[retry] 子批 {b} 第 {attempt+1} 次调用失败: {err}")
        data = None
        time.sleep(5)
    if data is None:
        raise SystemExit(f"[FAIL] 子批 {b} 补充替换两轮均不合规")
    for q in data["queries"]:
        replacements[q["id"]] = q
    calls.append({"batch": b, "slots": [q["id"] for q in slots],
                  "prompt_sha256": hashlib.sha256(prompt_text.encode("utf-8")).hexdigest(),
                  "response_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                  "stop_reason": stop,
                  "usage": {"input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens")},
                  "response_text": text})


pool_a, pool_b = unused[:half], unused[half:]
if slots_1a:
    run_group("1a", slots_1a, pool_a,
              "重写题的 evidence 必须从这份清单中选恰好 1 条（单记忆直接，摘要能完整回答）：[" + ", ".join(pool_a) + "]。各题记忆互不相同。")
if slots_partial:
    run_group("2a", slots_partial, pool_b,
              "重写题的 evidence 必须从这份清单中选恰好 1 条（部分回答题：问题合理、摘要只能答一部分，missing 必须诚实）：[" + ", ".join(pool_b) + "]。各题记忆互不相同。")

doc = {
    "note": "plan/26 修订 3 补充轮 v3：1a/1b 子批间记忆重叠槽位与剩余部分槽位改写到未占用记忆（凑足不同记忆数 ≥72）",
    "generated_at": datetime.now(timezone.utc).isoformat(),
    "flagged": [{"id": q["id"], "q": q["q"], "evidence": q["evidence"], "reason": reason}
                for qs, reason in ((slots_1a, "1a/1b 重叠"), (slots_partial, "不同记忆数缺口")) for q in qs],
    "queries": list(replacements.values()),
    "calls": calls,
}
OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"[OK] 补充替换 {len(replacements)} 题 → {OUT.name}")
