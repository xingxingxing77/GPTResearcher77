# -*- coding: utf-8 -*-
"""plan/39 Part Z：Z081 根治变体实验（判定调用层重放，不改产品）。

V0=现状提示词；V1=提示词加"快速筛选，不要长推理"；V2=请求体加思考控制参数
（先小请求探测 ARK 兼容端点是否支持）。每变体重放已捕获的 Z081 判定提示词 3 次，
记录耗时/停止原因/用量/块类型/可解析 JSON 与否。采纳判据见 plan/39 §3。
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
OUT = W / "z081_variants.json"
PROMPT_FILE = W / "normal_year20_z081_judge_prompt.json"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

KEY = os.environ["ARK_API_KEY"]
cap = json.loads(PROMPT_FILE.read_text(encoding="utf-8"))
BASE_URL = os.environ.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding/v3").rstrip("/")

ANTI_OVERTHINK = "这是快速筛选任务：不要展开长推理，逐条对照查询核心问题所需事实即可，直接输出 JSON 数组。"


def call(body, timeout=300.0):
    t0 = time.perf_counter()
    with httpx.Client(trust_env=False, timeout=timeout) as c:
        r = c.post(f"{BASE_URL}/v1/messages",
                   headers={"x-api-key": KEY, "anthropic-version": "2023-06-01"},
                   json=body)
    dt = round(time.perf_counter() - t0, 1)
    return r, dt


def base_body(system, user, extra=None):
    body = {
        "model": "glm-5.3-flash",
        "max_tokens": 8192,
        "temperature": 0.0,
        "messages": [{"role": "user", "content": user}],
    }
    if system:
        body["system"] = system
    if extra:
        body.update(extra)
    return body


def summarize(r, dt):
    try:
        data = r.json()
    except Exception:
        return {"status": r.status_code, "seconds": dt, "parse_fail": True,
                "body_head": r.text[:200]}
    blocks = [b for b in (data.get("content") or []) if isinstance(b, dict)]
    text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
    ok_parse = bool(re.search(r"\[[\s\S]*?\]", text))
    return {
        "status": r.status_code, "seconds": dt,
        "stop_reason": data.get("stop_reason"),
        "usage": data.get("usage"),
        "block_types": [b.get("type") for b in blocks],
        "thinking_chars": sum(len(b.get("thinking") or "") for b in blocks),
        "text": text[:100],
        "json_parse_ok": ok_parse,
    }


# ---- 探测：思考控制参数是否被接受（小请求）----
probes = {}
probe_user = "只回答：1+1=?直接输出数字。"
probe_variants = {
    "thinking_disabled": {"thinking": {"type": "disabled"}},
    "thinking_budget2048": {"thinking": {"type": "enabled", "budget_tokens": 2048}},
}
for name, extra in probe_variants.items():
    try:
        r, dt = call(base_body("你是计算器。", probe_user, extra), timeout=60.0)
        probes[name] = {"status": r.status_code, "seconds": dt, "body_head": r.text[:300]}
    except Exception as exc:
        probes[name] = {"error": f"{type(exc).__name__}: {str(exc)[:150]}"}
    print(f"probe {name}: {json.dumps(probes[name], ensure_ascii=False)[:200]}", flush=True)

thinking_supported = [k for k, v in probes.items() if v.get("status") == 200]

# ---- 变体重放：Z081 判定提示词 × 3 ----
variants = {"V0_现状": {"system": cap["system"]}}
variants["V1_快速筛选提示词"] = {"system": (cap["system"] + "\n" + ANTI_OVERTHINK).strip()}
for k in thinking_supported:
    tag = "V2_" + k
    variants[tag] = {"system": cap["system"], "extra": probe_variants[k]}
print("variants:", list(variants), flush=True)

results = {}
for name, cfg in variants.items():
    runs = []
    for i in range(1, 4):
        r, dt = call(base_body(cfg["system"], cap["user"], cfg.get("extra")))
        s = summarize(r, dt)
        s["attempt"] = i
        runs.append(s)
        print(f"{name} try{i}: {json.dumps(s, ensure_ascii=False)[:220]}", flush=True)
    ok = sum(1 for s in runs if s.get("json_parse_ok"))
    fast = sum(1 for s in runs if s.get("seconds", 999) < 60)
    results[name] = {"runs": runs, "parse_ok": f"{ok}/3", "under60s": f"{fast}/3"}
    print(f"== {name}: parse_ok={ok}/3 under60s={fast}/3", flush=True)

OUT.write_text(json.dumps({"probes": probes, "thinking_supported": thinking_supported,
                           "results": results}, ensure_ascii=False, indent=1), encoding="utf-8")
print("saved", OUT, flush=True)
