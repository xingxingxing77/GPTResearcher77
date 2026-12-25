"""相关性选择器（M3）：收编原 context/compression.py 的 ContextCompressor 行为。

两条路径与旧实现逐分支对齐（契约 C17，等价性推理见计划决策 D5）：
    快路径：总字数 < compression_threshold 且条目数 ≤ max_results → 全部保留
    慢路径：切块（1000/100）→ EmbeddingsFilter 阈值过滤 → 幸存片段作为条目
            （片段回链父来源 citation_id，多片段共享同一编号）

阈值来源（契约 C18）：cfg 为唯一权威；env 仅作未配置回退并告警一次。
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Callable, Sequence

from langchain_classic.retrievers import ContextualCompressionRetriever
from langchain_classic.retrievers.document_compressors import (
    DocumentCompressorPipeline,
    EmbeddingsFilter,
)
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from langchain_text_splitters import RecursiveCharacterTextSplitter

from ..context_model import Origin, Purpose, SourceDocument
from ...retrieval.context_retriever import _MAX_CONTENT_CHARS
from .base import DropRecord, ScoredDocument, SelectionResult

logger = logging.getLogger("research")

__all__ = ["RelevanceSelector", "DEFAULT_WEB_MAX_RESULTS", "resolve_similarity_threshold"]

# web 路径的装配上限（原 context_manager.get_similar_content_by_query 的 max_results=10）
DEFAULT_WEB_MAX_RESULTS = 10

_env_warned = False


def resolve_similarity_threshold(configured: float | None) -> float:
    """解析相似度阈值：cfg 值优先；未配置时回退 env 并告警一次（契约 C18）。"""
    global _env_warned
    if configured is not None:
        return float(configured)
    if not _env_warned:
        _env_warned = True
        logger.warning(
            "cfg.similarity_threshold 未配置，回退环境变量 SIMILARITY_THRESHOLD"
            "（请改在配置中设置 SIMILARITY_THRESHOLD）"
        )
    return float(os.environ.get("SIMILARITY_THRESHOLD", 0.35))


class _ScoredRetriever(BaseRetriever):
    """把装配条目喂给压缩流水线的薄检索器（替代 SearchAPIRetriever）。

    与 SearchAPIRetriever 的差异：条目已是 SourceDocument，且 metadata
    携带 citation_id 以便片段回链父来源（契约 C15）。
    """

    items: list[ScoredDocument] = []
    max_content_chars: int = _MAX_CONTENT_CHARS

    def _get_relevant_documents(
        self, query: str, *, run_manager: Any
    ) -> list[Document]:
        return [
            Document(
                page_content=(scored.document.content or "")[: self.max_content_chars],
                metadata={
                    "title": scored.document.title,
                    "source": scored.document.url,
                    "citation_id": scored.document.citation_id,
                    "origin": scored.document.origin.value,
                },
            )
            for scored in self.items
        ]


class RelevanceSelector:
    """嵌入相似度过滤（快/慢双路径）。"""

    name = "relevance"

    def __init__(
        self,
        *,
        embeddings: Any,
        similarity_threshold: float | None,
        compression_threshold: int,
        max_results: int = DEFAULT_WEB_MAX_RESULTS,
        max_content_chars: int = _MAX_CONTENT_CHARS,
        cost_callback: Callable[[float], None] | None = None,
        invoke_kwargs: dict[str, Any] | None = None,
    ) -> None:
        self.embeddings = embeddings
        self.similarity_threshold = resolve_similarity_threshold(similarity_threshold)
        self.compression_threshold = int(compression_threshold)
        self.max_results = int(max_results)
        self.max_content_chars = max_content_chars
        self.cost_callback = cost_callback
        self.invoke_kwargs = invoke_kwargs or {}

    async def select(
        self, items: Sequence[ScoredDocument], *, query: str, purpose: Purpose
    ) -> SelectionResult:
        # 快路径：内容少且条目数不超上限 → 全部保留（与旧实现一致，D5：无需截断）
        total_chars = sum(len(scored.document.content) for scored in items)
        if total_chars < self.compression_threshold and len(items) <= self.max_results:
            return SelectionResult(items=list(items))

        # 慢路径：与旧 ContextCompressor.async_get_context 对齐
        if self.cost_callback is not None:
            from ...utils.costs import estimate_embedding_cost
            from ...memory.embedding_providers import OPENAI_EMBEDDING_MODEL

            self.cost_callback(
                estimate_embedding_cost(model=OPENAI_EMBEDDING_MODEL, docs=[
                    {"raw_content": scored.document.content} for scored in items
                ])
            )

        input_chunk_count = len(items)
        retriever = ContextualCompressionRetriever(
            base_compressor=DocumentCompressorPipeline(
                transformers=[
                    RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=100),
                    EmbeddingsFilter(
                        embeddings=self.embeddings,
                        similarity_threshold=self.similarity_threshold,
                    ),
                ]
            ),
            base_retriever=_ScoredRetriever(
                items=list(items), max_content_chars=self.max_content_chars
            ),
        )
        relevant_docs = await asyncio.to_thread(
            retriever.invoke, query, **self.invoke_kwargs
        )

        kept: list[ScoredDocument] = []
        for chunk in relevant_docs[: self.max_results]:
            citation_id = chunk.metadata.get("citation_id")
            origin_raw = chunk.metadata.get("origin")
            kept.append(
                ScoredDocument(
                    document=SourceDocument(
                        url=str(chunk.metadata.get("source") or ""),
                        title=str(chunk.metadata.get("title") or ""),
                        content=str(chunk.page_content or ""),
                        origin=Origin(origin_raw) if origin_raw in Origin._value2member_map_ else Origin.WEB,
                        citation_id=citation_id if isinstance(citation_id, int) else None,
                    )
                )
            )
        dropped: list[DropRecord] = []
        if len(relevant_docs) > self.max_results:
            dropped.append(
                DropRecord(None, f"max_results_truncated:{len(relevant_docs) - self.max_results}")
            )
        if len(relevant_docs) < input_chunk_count:
            dropped.append(
                DropRecord(
                    None,
                    f"filtered_by_relevance:{input_chunk_count - len(relevant_docs)}",
                )
            )
        return SelectionResult(items=kept, dropped=dropped)
