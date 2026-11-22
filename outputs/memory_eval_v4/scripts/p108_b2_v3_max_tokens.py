# -*- coding: utf-8 -*-
"""plan/39 修订 1：V3=判定调用输出额度 8192→16384 的重放实验（先注册后跑数）。

机制假设（V0 实验钉死）：空文本=思考把 8192 输出额度吃光（stop_reason=max_tokens），
正文没空间。V3 把额度放到 16384，最坏思考也放得下正文。
判据同 V1/V2：Z081 判定提示词重放 3/3 可解析且 <60 秒→接线真实召回验证。
"""
import io
import json
import os
import re
import sys
import time
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
ROOT = Path(r"E:\GPT Researcher")

import httpx

W = ROOT / "outputs/memory_eval_v4/frozen/work"
OUT = W / "z081_v3_max_tokens.json"
PROMPT_FILE = W / "normal_year20_z081_judge_prompt.json"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

KEY = os.environ["ARK_API_KEY"]
cap = json.loads(PROMPT_FILE.read_text(encoding="utf-8"))
BASE_URL = os.environ.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding/v3").rstrip("/")


def call(max_tokens, timeout=300.0):
    body = {
        "model": "glm-5.3-flash",
        "max_tokens": max_tokens,
        "temperature": 0.0,
        "messages": [{"role": "user", "content": cap["user"]}],
    }
    if cap.get("system"):
        body["system"] = cap["system"]
    t0 = time.perf_counter()
    with httpx.Client(trust_env=False, timeout=timeout) as c:
        r = c.post(f"{BASE_URL}/v1/messages",
                   headers={"x-api-key": KEY, "anthropic-version": "2023-06-01"},
                   json=body)
    dt = round(time.perf_counter() - t0, 1)
    data = r.json()
    blocks = [b for b in (data.get("content") or []) if isinstance(b, dict)]
    text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
    return {
        "attempt": 0, "status": r.status_code, "seconds": dt,
        "stop_reason": data.get("stop_reason"),
        "usage": data.get("usage"),
        "thinking_chars": sum(len(b.get("thinking") or "") for b in blocks),
        "text": text[:100],
        "json_parse_ok": bool(re.search(r"\[[\s\S]*?\]", text)),
    }


runs = []
for i in range(1, 4):
    s = call(16384)
    s["attempt"] = i
    runs.append(s)
    print(f"V3_16384 try{i}: sec={s['seconds']} stop={s['stop_reason']} "
          f"parse={s['json_parse_ok']} usage_out={s['usage'].get('output_tokens')} "
          f"think={s['thinking_chars']} text={s['text'][:60]}", flush=True)
ok = sum(1 for s in runs if s["json_parse_ok"])
fast = sum(1 for s in runs if s["seconds"] < 60)
OUT.write_text(json.dumps({"variant": "V3_max_tokens_16384", "runs": runs,
                           "parse_ok": f"{ok}/3", "under60s": f"{fast}/3"},
                          ensure_ascii=False, indent=1), encoding="utf-8")
print(f"== V3: parse_ok={ok}/3 under60s={fast}/3", flush=True)
