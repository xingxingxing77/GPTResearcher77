# -*- coding: utf-8 -*-
"""plan/110 受控故障验收工装（构造/替身，不改产品代码）。

以默认配置（不设 RETRIEVER -> Tavily）或自定义检索器路径，用 PE02 固定问题跑一次
完整研究流程；LLM / 抓取 / 嵌入均为确定性替身（标注“构造/替身”），检索器本身
（TavilySearch / CustomRetriever）、适配器、执行器、账本与补查循环是真实产品代码。
仅用于验收读取：每个子查询的 zero_reason 分布、补查触发情况、警告事件、
tool.result 结局状态、retrieval_errors、报告是否拒答。

用法：
  .venv/Scripts/python.exe p110_research_harness.py --repo <repo> --scenario normal --out x.json
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import math
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
PE02_QUERY = "我们想核对槐栈蜂蜡作坊的加工边界，想确认蜂蜡是否会经过化学漂白、蜡布通常几层一套，以及旧蜂巢能否免费代炼。"
SUB_QUERIES = [
    "槐栈蜂蜡作坊是否采用化学漂白处理蜂蜡？",
    "槐栈蜂蜡作坊的蜡布通常几层组成一套？",
    "槐栈蜂蜡作坊是否免费代炼旧蜂巢？",
]
FACETS = [
    "蜂蜡是否采用化学漂白处理",
    "蜡布通常几层一套",
    "旧蜂巢能否免费代炼",
]
GAP_MARKERS = ("化学漂白", "漂白处理")
REPORT_TEXT = (
    "构造报告正文：关于蜂蜡是否化学漂白、蜡布层数与旧蜂巢代炼，现有资料有相应说明。"
    "本句由受控替身模型生成，仅用于验收工装。"
)


def _is_gap_query(query: str) -> bool:
    """第一个子查询（含其查询变体）：含漂白且不含蜡布（原始整句含蜡布，不算）。"""
    text = str(query or "")
    return any(m in text for m in GAP_MARKERS) and "蜡布" not in text


def _is_rewrite_query(query: str) -> bool:
    return str(query or "").startswith("模型改写")


class FakeResponse:
    def __init__(self, status_code: int, payload: Any = None, text: str = "") -> None:
        self.status_code = int(status_code)
        self._payload = payload
        self.text = text or (json.dumps(payload, ensure_ascii=False) if payload is not None else "")

    def json(self) -> Any:
        if self._payload is None:
            raise ValueError("empty payload")
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            import requests

            raise requests.HTTPError(
                f"{self.status_code} Error: plan110 injected", response=self
            )


class FakeEmbeddings:
    """构造嵌入：默认与查询同向；缺口场景下缺口子查询文本正交（不误触发弱证据/语义救回）。"""

    _DIM = 8
    orthogonal_phrases: tuple[str, ...] = ()

    def _vec(self, text: str) -> list[float]:
        raw = str(text or "")
        ortho = bool(type(self).orthogonal_phrases) and any(
            p in raw for p in type(self).orthogonal_phrases
        ) and "蜡布" not in raw
        v = [0.0] * self._DIM
        v[1 if ortho else 0] = 1.0
        return v

    def embed_query(self, text: str) -> list[float]:
        return self._vec("query-anchor " + str(text))

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    async def aembed_query(self, text: str) -> list[float]:
        return self.embed_query(text)

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        return self.embed_documents(texts)


class FakeMemory:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    def get_embeddings(self) -> FakeEmbeddings:
        return FakeEmbeddings()


class ListHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[dict[str, str]] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.records.append(
                {
                    "level": record.levelname,
                    "name": record.name,
                    "message": self.format(record),
                }
            )
        except Exception:
            pass


class CapturingSink:
    name = "plan110_harness"

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def emit(self, event: Any) -> None:
        data = getattr(event, "data", None)
        if isinstance(data, dict):
            data = dict(data)
        kind = getattr(event, "kind", "")
        kind_value = getattr(kind, "value", kind)
        self.events.append(
            {
                "kind": str(kind_value),
                "step": str(getattr(event, "step", "")),
                "message": str(getattr(event, "message", "")),
                "data": data,
            }
        )

    def flush(self) -> None:
        return None


def _fake_llm_response(messages: list[dict[str, Any]]) -> str:
    text = "\n".join(str(m.get("content", "")) for m in (messages or []))
    if "你是研究计划的覆盖检查器" in text:
        return json.dumps(
            {
                "facets": [{"text": item, "keywords": []} for item in FACETS],
                "coverage": [
                    {"facet_index": i, "covered_by": [i + 1]} for i in range(len(FACETS))
                ],
                "supplements": [],
            },
            ensure_ascii=False,
        )
    if "你是研究报告的答案覆盖检查器" in text:
        return json.dumps(
            {
                "answers": [
                    {
                        "facet_index": i,
                        "slots": [
                            {
                                "slot": facet,
                                "state": "met",
                                "quote": REPORT_TEXT[:28],
                                "kind": "direct",
                                "confirmation_required": False,
                                "confirmation_quote": "",
                            }
                        ],
                    }
                    for i, facet in enumerate(FACETS)
                ]
            },
            ensure_ascii=False,
        )
    if "你是研究报告的信息位补齐员" in text:
        return json.dumps({"answers": []}, ensure_ascii=False)
    if "你是研究报告的“资料缺口”抽取员" in text:
        return json.dumps(
            {"items": [{"facet_index": i, "report_absences": []} for i in range(len(FACETS))]},
            ensure_ascii=False,
        )
    if "请把下面这个问题改写成" in text:
        return '["模型改写查询甲"]'
    if "本任务涉及研究给定主题" in text or ("task:" in text and "agent_role_prompt" in text):
        return json.dumps(
            {"server": "研究员", "agent_role_prompt": "资料核对员。"},
            ensure_ascii=False,
        )
    if "为以下任务撰写" in text:
        return json.dumps(SUB_QUERIES, ensure_ascii=False)
    return REPORT_TEXT


def _install_stub_requests_post(scenario: str) -> dict[str, Any]:
    import requests

    state: dict[str, Any] = {"calls": [], "url_meta": {}}
    original_post = requests.post

    def stub_post(url, *args, **kwargs):
        url_s = str(url)
        if "api.tavily.com" not in url_s:
            return original_post(url, *args, **kwargs)
        body = kwargs.get("data")
        if body is None and len(args) >= 1:
            body = args[0]
        try:
            parsed = json.loads(body) if isinstance(body, str) else (body or {})
        except Exception:
            parsed = {}
        query = str(parsed.get("query") or "")
        state["calls"].append({"query": query, "scenario": scenario})
        if scenario == "key_missing":
            raise RuntimeError("构造场景缺密钥：TavilySearch 不应发起请求")
        if _is_rewrite_query(query):
            return FakeResponse(200, {"results": []})
        if scenario in ("empty", "http500", "http429") and _is_gap_query(query):
            if scenario == "empty":
                return FakeResponse(200, {"results": []})
            if scenario == "http500":
                return FakeResponse(500, {"error": "injected 500"})
            return FakeResponse(429, {"error": "injected 429"})
        digest = hashlib.md5(query.encode("utf-8")).hexdigest()[:12]
        result_url = f"https://stub.plan110.test/{scenario}/{digest}"
        content = (
            f"构造检索结果：{query[:80]}。这是受控替身返回的资料正文，仅用于验收工装，"
            "包含可核对的一般性描述。"
        )
        state["url_meta"][result_url] = {
            "url": result_url,
            "title": f"构造来源 {digest}",
            "raw_content": content,
        }
        return FakeResponse(
            200,
            {
                "results": [
                    {
                        "url": result_url,
                        "title": f"构造来源 {digest}",
                        "content": content,
                    }
                ]
            },
        )

    requests.post = stub_post
    return state


async def _run(args) -> dict[str, Any]:
    repo = Path(args.repo).resolve()
    sys.path.insert(0, str(repo))
    os.chdir(str(repo))
    os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
    os.environ["MEMORY_ENABLED"] = "false"
    os.environ["TAVILY_API_KEY"] = "" if args.scenario == "key_missing" else "tvly-plan110-stub"
    os.environ.pop("SEARCH_OUTCOME_SIGNAL", None)
    if args.scenario == "custom":
        os.environ["RETRIEVER"] = "custom"
        os.environ["RETRIEVER_ENDPOINT"] = f"http://127.0.0.1:{args.dossier_port}/search"
        os.environ["RETRIEVER_ARG_TASK"] = "PE02"
    else:
        os.environ.pop("RETRIEVER", None)
        os.environ.pop("RETRIEVER_ENDPOINT", None)
        os.environ.pop("RETRIEVER_ARG_TASK", None)

    import gpt_researcher
    import gpt_researcher.agent as agent_mod
    import gpt_researcher.stages.researcher as researcher_mod
    from gpt_researcher.events import bind_event_bus, new_event_bus, reset_event_bus
    from gpt_researcher.llm_provider.generic.base import GenericLLMProvider
    from gpt_researcher.retrievers.custom.custom import CustomRetriever
    from gpt_researcher.retrievers.tavily.tavily_search import TavilySearch

    loaded = str(Path(gpt_researcher.__file__).resolve())
    if not loaded.startswith(str(repo)):
        raise RuntimeError(f"gpt_researcher loaded from wrong repo: {loaded} (wanted {repo})")

    # ---- 构造/替身：LLM、抓取、嵌入、requests.post ----
    original_get_chat = GenericLLMProvider.get_chat_response

    async def fake_get_chat_response(self, messages, stream, websocket=None, **kwargs):
        return _fake_llm_response(messages)

    GenericLLMProvider.get_chat_response = fake_get_chat_response

    def _from_provider(cls, provider, chat_log=None, verbose=True, **kwargs):
        return cls(llm=None, chat_log=None, verbose=False)

    GenericLLMProvider.from_provider = classmethod(_from_provider)
    agent_mod.Memory = FakeMemory
    if args.scenario in ("empty", "http500", "http429"):
        FakeEmbeddings.orthogonal_phrases = GAP_MARKERS
    else:
        FakeEmbeddings.orthogonal_phrases = ()

    stub_state = _install_stub_requests_post(args.scenario)

    async def fake_plan_research_outline(*args_: Any, **kwargs_: Any) -> list[str]:
        return list(SUB_QUERIES)

    researcher_mod.plan_research_outline = fake_plan_research_outline

    log_handler = ListHandler()
    root_logger = logging.getLogger()
    root_logger.addHandler(log_handler)
    old_level = root_logger.level
    if old_level == logging.NOTSET or old_level > logging.INFO:
        root_logger.setLevel(logging.INFO)

    bus = new_event_bus(task_id=f"plan110-{args.phase}-{args.scenario}")
    sink = CapturingSink()
    bus.attach(sink)
    bus_token = bind_event_bus(bus)
    started = time.time()
    try:
        researcher = gpt_researcher.GPTResearcher(
            query=PE02_QUERY,
            report_type="research_report",
            report_source="web",
            agent="研究员",
            role="资料核对员",
            websocket=None,
            verbose=False,
        )
        researcher.retrievers = [CustomRetriever if args.scenario == "custom" else TavilySearch]

        async def fake_browse_urls(urls: list[str]) -> list[dict[str, Any]]:
            out = []
            for url in urls:
                meta = stub_state["url_meta"].get(url)
                if meta:
                    out.append(dict(meta))
            return out

        researcher.scraper_manager.browse_urls = fake_browse_urls
        context = await researcher.conduct_research()
        report = await researcher.write_report()
    finally:
        reset_event_bus(bus_token)
        root_logger.removeHandler(log_handler)
        root_logger.setLevel(old_level)
        GenericLLMProvider.get_chat_response = original_get_chat

    rc = researcher.research_context
    sub_rows = []
    for entry in rc.state.sub_queries:
        sub_rows.append(
            {
                "query_id": getattr(entry, "query_id", None),
                "text": entry.text,
                "status": entry.status,
                "attempts": entry.attempts,
                "zero_reason": entry.zero_reason,
                "variant_queries": list(entry.variant_queries or []),
                "retrieval_errors": list(getattr(entry, "retrieval_errors", []) or []),
                "evidence_refs": list(entry.evidence_refs or []),
                "recovered_by": getattr(entry, "recovered_by", ""),
            }
        )
    zero_dist: dict[str, int] = {}
    for row in sub_rows:
        key = row["zero_reason"] or "(none)"
        zero_dist[key] = zero_dist.get(key, 0) + 1

    semantic_meta = rc.semantic_reuse_meta if isinstance(rc.semantic_reuse_meta, dict) else {}
    weak_meta = rc.weak_evidence_meta if isinstance(rc.weak_evidence_meta, dict) else {}
    rewrite_meta = rc.llm_rewrite_meta if isinstance(rc.llm_rewrite_meta, dict) else {}
    plan_cov = rc.plan_coverage if isinstance(rc.plan_coverage, dict) else {}

    warnings = [e for e in sink.events if e["kind"] in ("ui.warning", "warning")]
    tool_results = [e for e in sink.events if e["kind"] == "tool.result"]
    memory_error_lines = [
        r for r in log_handler.records if "memory.error" in r["message"]
    ]
    error_lines = [r for r in log_handler.records if r["level"] in ("ERROR", "CRITICAL")]

    retry_entries = [
        r for r in sub_rows if r["attempts"] > 1 and r["retrieval_errors"]
    ]
    variant_entries = [r for r in sub_rows if r["variant_queries"]]
    report_text = str(report or "")
    return {
        "phase": args.phase,
        "scenario": args.scenario,
        "repo": str(repo),
        "commit": args.commit,
        "harness_note": "LLM/抓取/嵌入用确定性替身（构造/替身）；检索器、适配器、执行器、账本、补查循环为真实产品代码",
        "query": PE02_QUERY,
        "model": {"name": "fake-llm-harness", "real_model": False},
        "dossier_port": args.dossier_port if args.scenario == "custom" else None,
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "wall_sec": round(time.time() - started, 2),
        "sub_queries": sub_rows,
        "zero_reason_distribution": zero_dist,
        "triggers": {
            "retry_executed_count": len(retry_entries),
            "retry_entries": [r["text"] for r in retry_entries],
            "variant_triggered": bool(variant_entries),
            "variant_queries": [
                {"text": r["text"], "variants": r["variant_queries"]}
                for r in variant_entries
            ],
            "semantic_meta": {
                "gaps": semantic_meta.get("gaps"),
                "recovered": semantic_meta.get("recovered"),
                "failed_reason": semantic_meta.get("failed_reason"),
            },
            "semantic_recovered_count": len(semantic_meta.get("recovered") or []),
            "weak_detected_count": len(weak_meta.get("detected") or []),
            "llm_rewrite_attempted_count": len(rewrite_meta.get("attempted") or []),
            "llm_rewrite_recovered_count": rewrite_meta.get("recovered"),
            "llm_rewrite_attempts": [
                {
                    "query": a.get("query"),
                    "status": a.get("status"),
                    "queries": a.get("queries"),
                }
                for a in (rewrite_meta.get("attempted") or [])
            ],
        },
        "warnings": warnings,
        "tool_result_statuses": [
            {
                "tool": (e.get("data") or {}).get("tool") if isinstance(e.get("data"), dict) else e.get("step"),
                "status": (e.get("data") or {}).get("status") if isinstance(e.get("data"), dict) else None,
                "step": e.get("step"),
            }
            for e in tool_results
        ],
        "retrieval_errors": sorted(
            {
                err
                for r in sub_rows
                for err in (r["retrieval_errors"] or [])
            }
        ),
        "memory_error_lines": len(memory_error_lines),
        "error_log_lines": [r["message"][:300] for r in error_lines[:10]],
        "plan_coverage_meta": {
            k: plan_cov.get(k) for k in ("source", "measured", "error", "dropped_facets")
        },
        "report": {
            "chars": len(report_text),
            "refused": bool(report_text and "未能为" in report_text and "收集到任何来源材料" in report_text),
            "prefix": report_text[:400],
        },
        "tavily_stub_calls": stub_state["calls"],
        "context_chars": len(str(context or "")),
        "events_count": len(sink.events),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", required=True)
    parser.add_argument("--phase", required=True)
    parser.add_argument("--scenario", required=True, choices=("key_missing", "empty", "http500", "http429", "normal", "custom"))
    parser.add_argument("--commit", default="")
    parser.add_argument("--out", required=True)
    parser.add_argument("--dossier-port", type=int, default=8792)
    args = parser.parse_args()
    result = asyncio.run(_run(args))
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({
        "phase": args.phase,
        "scenario": args.scenario,
        "zero_reason_distribution": result["zero_reason_distribution"],
        "retry": result["triggers"]["retry_executed_count"],
        "variant": result["triggers"]["variant_triggered"],
        "warnings": len(result["warnings"]),
        "wall_sec": result["wall_sec"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
