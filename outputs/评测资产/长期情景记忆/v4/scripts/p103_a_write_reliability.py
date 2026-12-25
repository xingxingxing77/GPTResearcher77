# -*- coding: utf-8 -*-
"""写卡可靠性采样：真实任务写卡到一次性集合，记录摘要调用成功/400/超时/兜底比例。

口径（交接卡 §5 第 3 项）：
- 4 条真实研究任务（3 条沿用 p93 已验证任务 + 1 条宽口径长报告任务，长报告
  上下文大，是 A2 案例 400 的高发形态）；
- 写卡到一次性集合 gptr_write_reliability_20261121（空集合断言，跑完删除）；
- 观测点：
  * 摘要 HTTP 调用逐次记录（状态码/耗时）——过滤条件：摘要标志开启期间的
    chat/completions 调用（第一次 400 会被内部静默重试，只有逐次记录才看得见）；
  * 摘要调用整体结果（成功/异常）与是否走了抽取式兜底；
  * write_run 状态与写后点数。
主库 expanded2 不参与；本集合只服务本次采样。
"""
import asyncio
import io
import json
import os
import sys
import time
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))
import httpx

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())
os.environ["FAST_LLM"] = "openai:glm-5.3-flash"
os.environ["SMART_LLM"] = "openai:glm-5.3-flash"
os.environ["STRATEGIC_LLM"] = "openai:glm-5.3-flash"
os.environ["OPENAI_BASE_URL"] = "https://ark.cn-beijing.volces.com/api/coding/v3"
if os.environ.get("ARK_API_KEY"):
    os.environ["OPENAI_API_KEY"] = os.environ["ARK_API_KEY"]
os.environ["LLM_KWARGS"] = "{}"
os.environ["MEMORY_ENABLED"] = "true"
os.environ["MEMORY_COLLECTION"] = "gptr_write_reliability_20261121"
os.environ["MEMORY_SCOPE"] = "write-reliability"
os.environ["EMBEDDING"] = "ollama:bge-m3"

import gpt_researcher.memory.episodic_memory as epi
from gpt_researcher.agent import GPTResearcher  # noqa: E402

COLL = "gptr_write_reliability_20261121"
OUT = ROOT / "outputs/评测资产/长期情景记忆/v4/write_reliability_2026-11-21"
OUT.mkdir(parents=True, exist_ok=True)

WRITE_QUERIES = [
    "2025 年国际海事组织（IMO）航运脱碳规则有哪些新进展？",
    "日本福岛核污染水排海 2025 年的监测与周边国家反应如何？",
    "2025 年全球咖啡价格为什么上涨？主要产区天气和库存情况如何？",
    "2025 年全球能源转型全景：电力、碳市场、新能源汽车与储能各自进展和相互影响如何？",
]

_summary_flag = {"on": False}
_http_log: list[dict] = []
_orig_post = httpx.AsyncClient.post


async def rec_post(self, url, **kwargs):
    t = time.perf_counter()
    r = await _orig_post(self, url, **kwargs)
    if _summary_flag["on"] and "chat/completions" in str(url):
        model = None
        try:
            body = kwargs.get("json")
            if isinstance(body, dict):
                model = body.get("model")
        except Exception:
            pass
        _http_log.append({"status": r.status_code,
                          "seconds": round(time.perf_counter() - t, 1),
                          "model": model})
    return r


httpx.AsyncClient.post = rec_post

_orig_sum_call = epi._async_openai_chat
SUMMARY_CALLS: list[dict] = []
_orig_fallback = epi._fallback_summary
FALLBACK_USED: list[bool] = []


async def rec_sum_call(**kwargs):
    _summary_flag["on"] = True
    _http_log.clear()
    t = time.perf_counter()
    ok = True
    rec: dict = {}
    try:
        r = await _orig_sum_call(**kwargs)
        rec = {"seconds": round(time.perf_counter() - t, 1), "ok": True,
               "text_chars": len(r or ""), "http_attempts": list(_http_log)}
        return r
    except Exception as exc:
        ok = False
        rec = {"seconds": round(time.perf_counter() - t, 1), "ok": False,
               "err": f"{type(exc).__name__}: {str(exc)[:150]}",
               "http_attempts": list(_http_log)}
        raise
    finally:
        _summary_flag["on"] = False
        SUMMARY_CALLS.append(rec)


def rec_fallback(snapshot):
    FALLBACK_USED.append(True)
    return _orig_fallback(snapshot)


epi._async_openai_chat = rec_sum_call
epi._fallback_summary = rec_fallback


def qcount():
    with httpx.Client(trust_env=False, timeout=10) as c:
        r = c.get(f"{os.environ.get('MEMORY_QDRANT_URL','http://127.0.0.1:6333')}/collections/{COLL}")
        if r.status_code == 404:
            return 0
        return r.json()["result"]["points_count"]


def ensure_collection():
    with httpx.Client(trust_env=False, timeout=10) as c:
        r = c.get(f"{os.environ.get('MEMORY_QDRANT_URL','http://127.0.0.1:6333')}/collections/{COLL}")
        if r.status_code == 404:
            r = c.put(f"{os.environ.get('MEMORY_QDRANT_URL','http://127.0.0.1:6333')}/collections/{COLL}",
                      json={"vectors": {"size": 1024, "distance": "Cosine"}})
            r.raise_for_status()
        else:
            assert r.json()["result"]["points_count"] == 0, "集合非空，先换名或清空"


def delete_collection():
    with httpx.Client(trust_env=False, timeout=10) as c:
        c.delete(f"{os.environ.get('MEMORY_QDRANT_URL','http://127.0.0.1:6333')}/collections/{COLL}")


async def run_task(query: str, tag: str, results: dict):
    before = qcount()
    SUMMARY_CALLS.clear()
    FALLBACK_USED.clear()
    researcher = GPTResearcher(query=query, report_type="research_report")
    t0 = time.perf_counter()
    await researcher.conduct_research()
    report = await researcher.write_report()
    total = round(time.perf_counter() - t0, 1)
    after = qcount()
    rec = {
        "tag": tag, "query": query,
        "writes": after - before,
        "total_seconds": total,
        "report_chars": len(report),
        "summary_calls": list(SUMMARY_CALLS),
        "summary_fallback_used": bool(FALLBACK_USED),
        "http_log_err": "",
    }
    (OUT / f"{tag}.md").write_text(report, encoding="utf-8")
    print(json.dumps({k: rec[k] for k in ("tag", "writes", "total_seconds",
                                          "summary_fallback_used")},
                     ensure_ascii=False), flush=True)
    results["write"].append(rec)


async def main():
    ensure_collection()
    results: dict = {"collection": COLL, "write": []}
    aborted = None
    for i, q in enumerate(WRITE_QUERIES, 1):
        try:
            await run_task(q, f"write_{i}", results)
        except Exception as exc:
            err = f"{type(exc).__name__}: {str(exc)[:200]}"
            results["write"].append({"tag": f"write_{i}", "query": q,
                                     "crash": err,
                                     "summary_calls": list(SUMMARY_CALLS)})
            print(f"write_{i} CRASH {err}", flush=True)
            if "429" in err:
                aborted = f"429 at write_{i}"
                break
    (OUT / "write_reliability_result.json").write_text(
        json.dumps({**results, "aborted": aborted}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    delete_collection()
    print("collection deleted; saved", OUT / "write_reliability_result.json", flush=True)


asyncio.run(main())
