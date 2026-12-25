# -*- coding: utf-8 -*-
"""W1 冻结集出题（plan/26）：火山引擎 GLM-5.3-flash 两批 API 调用，SSE 流式读取。

物理隔离：请求上下文只有 本批次提示词 + memory_bank_for_generator_v7.json（118 条摘要）。
批次一 = 直接查询 40 条（单记忆 20 + 双记忆 20）；批次二 = 部分 16 + 无关 24。
修订 1（plan/26）：传输改为流式——非流式读超时 600s×2 失败（留档 w1_raw_batch1.json）；
模型/提示词/构成/封存流程不变。
原始响应留档 frozen/work/w1_raw_batch{1,2}.json（含提示词/摘要哈希、响应全文、用量）。
用法：python -I p50_a_w1_generate.py <1|2>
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
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
BANK = WORK / "memory_bank_for_generator_v7.json"

BATCH = sys.argv[1] if len(sys.argv) > 1 else ""
if BATCH not in ("1", "2", "1a", "1b", "2a", "2b"):
    raise SystemExit("用法: python -I p50_a_w1_generate.py <1|2|1a|1b|2a|2b>")

PROMPT = WORK / f"generation_prompt_w1_batch{BATCH}.md"
OUT = WORK / f"w1_raw_batch{BATCH}.json"
ATTEMPT_DEADLINE_S = 1800.0  # 单次尝试总闸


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
prompt_text = PROMPT.read_text(encoding="utf-8")
bank_text = BANK.read_text(encoding="utf-8")
user_content = (prompt_text + "\n\n---\n\n以下是你能拿到的记忆摘要文件 `memory_bank_for_generator_v7.json` 的完整内容：\n\n"
                + bank_text)

system = ("你是严谨的记忆检索评测出题员。你只依据给定的记忆摘要出题，evidence 标注必须诚实。"
          "最终只输出一个 JSON 对象，不要输出任何解释文字或 markdown 代码块。")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def call_stream(max_tokens: int):
    """SSE 流式调用；返回 (text, usage, stop_reason, err)。"""
    body = {"model": MODEL, "max_tokens": max_tokens, "system": system,
            "messages": [{"role": "user", "content": user_content}], "stream": True}
    headers = {"x-api-key": KEY, "anthropic-version": "2023-06-01", "accept": "text/event-stream"}
    text_parts, usage, stop_reason = [], {}, None
    t0 = time.time()
    try:
        with httpx.Client(trust_env=False,
                          timeout=httpx.Timeout(60.0, read=300.0, write=60.0, pool=60.0)) as client:
            with client.stream("POST", f"{BASE}/v1/messages", headers=headers, json=body) as resp:
                if resp.status_code != 200:
                    detail = resp.read().decode("utf-8", "replace")[:200]
                    return None, None, None, f"http {resp.status_code}: {detail}"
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


record = {
    "batch": BATCH,
    "prompt_file": PROMPT.name, "prompt_sha256": sha(PROMPT.read_bytes()),
    "bank_file": BANK.name, "bank_sha256": sha(BANK.read_bytes()),
    "model": MODEL, "base_url": BASE,
    "transport": "SSE 流式（plan/26 修订 1）",
    "temperature": "API 默认（未传 temperature，Anthropic 兼容端点默认 1.0，采样多样性）",
    "attempt_deadline_s": ATTEMPT_DEADLINE_S,
    "request_user_chars": len(user_content),
    "attempts": [],
    "generated_at": datetime.now(timezone.utc).isoformat(),
}

final_text, final_usage, final_stop = None, None, None
for attempt in range(1, 3):  # 同一提示词最多 2 次尝试（plan/26 §1 打回重生成条款）
    mt_used = None
    for mt in (65536, 32768, 16384):  # 上限被端点拒绝时逐级减半
        text, usage, stop, err = call_stream(mt)
        mt_used = mt
        att = {"attempt": attempt, "max_tokens": mt, "elapsed_s": None}
        if err:
            att["error"] = err
            record["attempts"].append(att)
            if "http 400" in err and ("max_tokens" in err or "token" in err.lower()):
                continue  # 上限被拒 → 减半重试
            break  # 其他错误 → 进入下一次尝试
        att.update({"stop_reason": stop,
                    "usage": {"input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens")},
                    "text_chars": len(text)})
        record["attempts"].append(att)
        if stop == "max_tokens":
            text = None  # 截断视为不合规，重试
        else:
            final_text, final_usage, final_stop = text, usage, stop
        break
    if final_text is not None:
        break
    time.sleep(5)

if final_text is None:
    OUT.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    raise SystemExit(f"[FAIL] 批次 {BATCH} 两次尝试均未得到完整输出，详见 {OUT.name}")

record["response_text"] = final_text
record["stop_reason"] = final_stop
record["usage"] = {"input_tokens": final_usage.get("input_tokens"), "output_tokens": final_usage.get("output_tokens")}
record["response_sha256"] = sha(final_text.encode("utf-8"))
OUT.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"[OK] 批次 {BATCH} 完成：{len(final_text)} 字符，stop={final_stop}，"
      f"用量 输入{record['usage']['input_tokens']}/输出{record['usage']['output_tokens']}，写入 {OUT.name}")
