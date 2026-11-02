"""对拍夹具装置（P0）：以确定性 mock 驱动真实上下文代码路径，录制/比对 golden 输出。

用法：
    录制：GPT_RECORD_GOLDEN=1 python -m pytest tests/context/test_golden_parity.py
    比对：python -m pytest tests/context/test_golden_parity.py   （常态）

确定性保证：
- 所有 LLM 调用（子查询规划 / curator）patch 为固定返回；
- 检索器 / 抓取器 / 向量库 / 嵌入均为确定性假实现；
- random.seed 固定（researcher._search_relevant_source_urls 会 shuffle URL）。
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
from pathlib import Path
from typing import Any

import pytest
from langchain_core.documents import Document

FIXTURE_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "context_golden"
RANDOM_SEED = 20261101

ORIGINAL_QUERY = "上下文管理重构的验收方法有哪些？"
SUB_QUERIES = ["子查询A：对拍夹具设计", "子查询B：契约测试实践"]

# 与 FakeRetriever.results_per_query 键保持一致
RETRIEVER_RESULTS_PER_QUERY: dict[str, list[dict[str, str]]] = {
    SUB_QUERIES[0]: [
        {"href": "https://docs.example.com/golden-1", "title": "对拍夹具设计指南"},
        {"href": "https://docs.example.com/golden-2", "title": "确定性测试要点"},
    ],
    SUB_QUERIES[1]: [
        {"href": "https://docs.example.com/golden-3", "title": "契约测试实践"},
    ],
    ORIGINAL_QUERY: [
        {"href": "https://docs.example.com/golden-4", "title": "总览：上下文重构"},
    ],
}

# 每个 URL 对应的确定性正文（慢路径总长 > 8000 字符以触发嵌入过滤）
_CHINESE_SENTENCE = "上下文装配的每一步都必须可回放、可对账、可回滚，这是重构期间的唯一纪律。"
_ENGLISH_SENTENCE = "Context assembly must be replayable, auditable and reversible at every step."


def _doc_text(url: str, length: int) -> str:
    parts: list[str] = [f"正文来源 {url}。"]
    i = 0
    while sum(len(p) for p in parts) < length:
        sentence = _CHINESE_SENTENCE if i % 2 == 0 else _ENGLISH_SENTENCE
        parts.append(f"第{i:04d}段：{sentence}")
        i += 1
    return "".join(parts)[:length]


SCRAPED_CONTENT_PER_URL: dict[str, dict[str, str]] = {
    url: {
        "url": url,
        "title": title,
        "raw_content": _doc_text(url, 3000),
    }
    for url, title in {
        "https://docs.example.com/golden-1": "对拍夹具设计指南",
        "https://docs.example.com/golden-2": "确定性测试要点",
        "https://docs.example.com/golden-3": "契约测试实践",
        "https://docs.example.com/golden-4": "总览：上下文重构",
    }.items()
}

SHORT_SCRAPED_CONTENT_PER_URL: dict[str, dict[str, str]] = {
    url: {**entry, "raw_content": _doc_text(url, 600)}
    for url, entry in SCRAPED_CONTENT_PER_URL.items()
}

WRITTEN_SECTIONS = [
    {
        "section_title": "第一章 对拍夹具",
        "written_content": _doc_text("written://section-1", 2500),
    },
    {
        "section_title": "第二章 契约测试",
        "written_content": _doc_text("written://section-2", 2500),
    },
]

CURATED_LLM_RESPONSE = json.dumps(
    [
        {
            "Title": "精选：对拍夹具设计指南",
            "Content": SCRAPED_CONTENT_PER_URL["https://docs.example.com/golden-1"]["raw_content"][:500],
            "Source": "https://docs.example.com/golden-1",
        },
        {
            "Title": "精选：契约测试实践",
            "Content": SCRAPED_CONTENT_PER_URL["https://docs.example.com/golden-3"]["raw_content"][:500],
            "Source": "https://docs.example.com/golden-3",
        },
    ],
    ensure_ascii=False,
)


from langchain_core.embeddings import Embeddings as _LangChainEmbeddings


class FakeEmbeddings(_LangChainEmbeddings):
    """确定性假嵌入：偶数哈希 → 基向量 e1（与查询同向，必过阈值），奇数 → e2（必被过滤）。

    继承 LangChain Embeddings 基类以满足 EmbeddingsFilter 的 pydantic 实例校验。
    """

    _DIM = 8

    def _vec(self, text: str) -> list[float]:
        digest = hashlib.md5(text.encode("utf-8")).digest()
        base = digest[0] % 2  # 0 → 与查询同向；1 → 正交
        v = [0.0] * self._DIM
        v[base * 3] = 1.0
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]

    def embed_query(self, text: str) -> list[float]:
        return self._vec("query-anchor")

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


class FakeRetriever:
    """确定性检索器：按查询返回固定结果（仅 href/title，强制走 browse_urls 抓取分支）。"""

    results_per_query: dict[str, list[dict[str, str]]] = RETRIEVER_RESULTS_PER_QUERY
    scraped: dict[str, dict[str, str]] = SCRAPED_CONTENT_PER_URL

    def __init__(self, query: str, query_domains: list[str] | None = None, **kwargs: Any) -> None:
        self.query = query
        self.query_domains = query_domains or []

    def search(self, max_results: int | None = None) -> list[dict[str, str]]:
        return list(self.results_per_query.get(self.query, []))


class FakeVectorStore:
    def __init__(self, docs: list[Document]) -> None:
        self.docs = docs

    async def asimilarity_search(self, query: str, k: int, filter: dict | None = None) -> list[Document]:
        return list(self.docs[:k])


VECTORSTORE_DOCS = [
    Document(
        page_content=_doc_text("vectorstore://chunk-1", 1200),
        metadata={"source": "https://kb.example.com/doc-1", "title": "知识库文档一"},
    ),
    Document(
        page_content=_doc_text("vectorstore://chunk-2", 1200),
        metadata={"source": "https://kb.example.com/doc-2", "title": "知识库文档二"},
    ),
]


def build_web_researcher(monkeypatch: pytest.MonkeyPatch, *, short_content: bool = False):
    """构造走完整 web 研究路径的 GPTResearcher，所有外部交互均为确定性假实现。"""
    from gpt_researcher import GPTResearcher

    scraped = SHORT_SCRAPED_CONTENT_PER_URL if short_content else SCRAPED_CONTENT_PER_URL

    async def fake_plan_research_outline(*args: Any, **kwargs: Any) -> list[str]:
        return list(SUB_QUERIES)

    async def fake_browse_urls(urls: list[str]) -> list[dict[str, str]]:
        return [dict(scraped[url]) for url in urls if url in scraped]

    monkeypatch.setattr("gpt_researcher.agent.Memory", FakeMemory)
    monkeypatch.setattr(
        "gpt_researcher.stages.researcher.plan_research_outline", fake_plan_research_outline
    )
    researcher = GPTResearcher(
        query=ORIGINAL_QUERY,
        report_type="research_report",
        report_source="web",
        agent="研究员",
        role="上下文重构评审员",
        websocket=None,
        verbose=False,
    )
    researcher.retrievers = [FakeRetriever]
    monkeypatch.setattr(researcher.scraper_manager, "browse_urls", fake_browse_urls)
    return researcher


def build_vectorstore_researcher(monkeypatch: pytest.MonkeyPatch):
    from gpt_researcher import GPTResearcher
    from gpt_researcher.vector_store import VectorStoreWrapper

    async def fake_plan_research_outline(*args: Any, **kwargs: Any) -> list[str]:
        return list(SUB_QUERIES)

    monkeypatch.setattr("gpt_researcher.agent.Memory", FakeMemory)
    monkeypatch.setattr(
        "gpt_researcher.stages.researcher.plan_research_outline", fake_plan_research_outline
    )
    researcher = GPTResearcher(
        query=ORIGINAL_QUERY,
        report_type="research_report",
        report_source="langchain_vector_store",
        agent="研究员",
        role="上下文重构评审员",
        websocket=None,
        verbose=False,
        vector_store=FakeVectorStore(VECTORSTORE_DOCS),
    )
    researcher.vector_store = VectorStoreWrapper(FakeVectorStore(VECTORSTORE_DOCS))
    return researcher


def record_or_compare(name: str, value: Any, *, mode: str = "parity") -> None:
    """录制或比对 golden。mode="doc" 的夹具仅作旧行为存档（见计划 §0/M2）。"""
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    path = FIXTURE_DIR / f"{name}.json"
    payload = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=False)
    if os.environ.get("GPT_RECORD_GOLDEN") == "1":
        path.write_text(payload + "\n", encoding="utf-8")
        pytest.skip(f"已录制 golden：{name}")
    if mode == "doc":
        pytest.skip(f"存档型 golden（{name}）不参与常态比对")
    if not path.exists():
        pytest.fail(f"缺少 golden 夹具：{path}（请用 GPT_RECORD_GOLDEN=1 录制）")
    expected = path.read_text(encoding="utf-8")
    assert payload + "\n" == expected, f"golden 不一致：{name}"
