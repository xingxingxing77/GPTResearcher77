# -*- coding: utf-8 -*-
"""测试：云端“逐字事实抽取”任务，对 D070/D192/D146 三条案例。"""
import json
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(r"E:\GPT Researcher")))
sys.path.insert(0, str(Path(r"E:\GPT Researcher\outputs\memory_eval_v4\scripts")))
import p32_b_crossmem_extract as ex  # noqa: E402
import p30_a2_write_side_consolidation as envmod  # noqa: E402

env = envmod.load_env()
KEY = env["ARK_API_KEY"]
BASE = env.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding").rstrip("/")
MODEL = env.get("ARK_GATE_MODEL", "glm-5.3-flash")

SYSTEM = (
    "你是事实抽取器。给定一条记忆的查询/摘要和来源页原文，请抽取来源页里**逐字出现**的、"
    "能补全该记忆的“事实句”。\n"
    "规则：\n"
    "1. 只抽取与记忆查询/摘要主题直接相关的事实；每条必须是来源页原文的连续子串；不要改写、不要总结。\n"
    "2. 优先抽取摘要里没有的数字、规则、条件、原因、因素。\n"
    "3. 如果来源页与摘要冲突，不要抽取冲突值。\n"
    "4. 最多 8 条；每条带 source_url。\n"
    "只输出 JSON：{\"facts\":[{\"text\":\"逐字句\",\"source_url\":\"...\"}]}；不要输出解释。"
)

graph = json.loads((ex.WORK / "source_graph.json").read_text(encoding="utf-8"))
out = []
with httpx.Client(timeout=240.0, trust_env=False) as client:
    for mid8 in ["f3b4dbaf", "b9400a90", "5af13502"]:
        v = ex.mem[mid8]
        pages = []
        kws = {"f3b4dbaf": ["光热"], "b9400a90": ["spegRNA", "设计规则", "pegRNA"], "5af13502": ["国内政治", "两党"]}[mid8]
        for c in graph["candidates"][mid8]:
            p = c.get("path")
            if not p:
                continue
            fp = ex.ROOT / p.replace(chr(92), "/")
            if not fp.exists():
                continue
            text = fp.read_text(encoding="utf-8", errors="ignore")
            if any(k in text for k in kws):
                pages.append(f"【来源页】{c['url']}（来源记忆 {c['source_memory_id']}）\n{text[:20000]}")
            if len(pages) >= 2:
                break
        if not pages:
            for c in graph["candidates"][mid8][:2]:
                p = c.get("path")
                if not p:
                    continue
                fp = ex.ROOT / p.replace(chr(92), "/")
                if fp.exists():
                    text = fp.read_text(encoding="utf-8", errors="ignore")
                    pages.append(f"【来源页】{c['url']}（来源记忆 {c['source_memory_id']}）\n{text[:20000]}")
        user = (f"记忆查询：{v['query']}\n\n当前摘要：\n{v['summary']}\n\n来源页原文：\n" + "\n\n".join(pages) +
                "\n\n请抽取能补全该记忆的逐字事实句，只输出 JSON。")
        body = {"model": MODEL, "max_tokens": 8192, "temperature": 0.0,
                "system": SYSTEM, "messages": [{"role": "user", "content": user}]}
        headers = {"x-api-key": KEY, "anthropic-version": "2023-06-01"}
        t = time.perf_counter()
        try:
            r = client.post(f"{BASE}/v1/messages", headers=headers, json=body)
            txt = ""
            if r.status_code == 200:
                data = r.json()
                txt = "".join(b.get("text", "") for b in data.get("content", [])
                              if isinstance(b, dict) and b.get("type") == "text").strip()
            out.append({"mid": mid8, "status": r.status_code, "len": len(txt), "text": txt,
                        "elapsed": round(time.perf_counter() - t, 1)})
            print(mid8, "status", r.status_code, "len", len(txt), flush=True)
        except Exception as e:
            out.append({"mid": mid8, "status": "exception", "error": str(e)})
            print(mid8, "exception", e, flush=True)
Path(r"E:/GPT Researcher/outputs/评测资产/长期情景记忆/v4/dev/p32_extract_cloud_test.json").write_text(
    json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
