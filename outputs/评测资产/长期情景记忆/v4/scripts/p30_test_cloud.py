# -*- coding: utf-8 -*-
"""测试：云端单条 + 2k 来源 + 空文本重试，对 3 条案例。"""
import asyncio
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(r"E:\GPT Researcher")))
sys.path.insert(0, str(Path(r"E:\GPT Researcher\outputs\memory_eval_v4\scripts")))
import p30_a2_write_side_consolidation as m  # noqa: E402

env = m.load_env()
api_key = env["ARK_API_KEY"]
base = env.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding").rstrip("/")
model = env.get("ARK_GATE_MODEL", "glm-5.3-flash")


async def main():
    out = []
    sem = asyncio.Semaphore(1)
    async with httpx.AsyncClient(timeout=m.TIMEOUT_S + 30.0, trust_env=False) as client:
        for mid8 in ["f3b4dbaf", "5af13502", "b9400a90"]:
            row = [r for r in m.mem_rows if r[0].startswith(mid8)][0]
            mid, q, s, urls = row
            src, used = m.select_source_paragraphs(q, s, json.loads(urls))
            text, err, usage = await m.call(client, sem, q, s, src, model, base, api_key)
            out.append({"mid": mid8, "err": err, "len": len(text) if text else None,
                        "text": text, "usage": usage})
            print(mid8, "err", err, "len", len(text) if text else None, flush=True)
    Path(r"E:/GPT Researcher/outputs/评测资产/长期情景记忆/v4/dev/p30_cloud_test.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


asyncio.run(main())
