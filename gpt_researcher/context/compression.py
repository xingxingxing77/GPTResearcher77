"""GPT Researcher 的上下文压缩工具。

本模块提供使用嵌入向量与相似度过滤来压缩文档、提取相关上下文的类。

压缩流程：
1. 将文档切分为片段
2. 按与查询的嵌入相似度过滤片段
3. 返回最相关的片段作为上下文

Classes:
    VectorstoreCompressor: 从向量库中检索上下文。
    ContextCompressor: 基于嵌入相似度压缩原始文档。
    WrittenContentCompressor: 压缩已写内容的章节。
"""

import asyncio
import os
from typing import Optional

from langchain_classic.retrievers import ContextualCompressionRetriever
from langchain_classic.retrievers.document_compressors import (
    DocumentCompressorPipeline,
    EmbeddingsFilter,
)
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from ..memory.embedding_providers import OPENAI_EMBEDDING_MODEL
from ..prompts import PromptFamily
from ..utils.costs import estimate_embedding_cost
from ..vector_store import VectorStoreWrapper
from ..retrieval.context_retriever import SearchAPIRetriever, SectionRetriever


class VectorstoreCompressor:
    """从向量库中检索并压缩上下文。

    在已有向量库上做相似度搜索，找出与给定查询相关的文档。

    Attributes:
        vector_store: 待搜索的向量库封装。
        max_results: 返回结果的最大数量。
        filter: 向量库查询的可选过滤条件。
    """

    def __init__(
        self,
        vector_store: VectorStoreWrapper,
        max_results: int = 7,
        filter: Optional[dict] = None,
        prompt_family: type[PromptFamily] | PromptFamily = PromptFamily,
        **kwargs,
    ):
        """初始化 VectorstoreCompressor。

        Args:
            vector_store: 待搜索的向量库。
            max_results: 返回结果的最大数量。
            filter: 查询的可选过滤条件字典。
            prompt_family: 用于格式化输出的提示词家族。
            **kwargs: 其他关键字参数。
        """
        self.vector_store = vector_store
        self.max_results = max_results
        self.filter = filter
        self.kwargs = kwargs
        self.prompt_family = prompt_family

    async def async_get_context(self, query: str, max_results: int = 5) -> str:
        """从向量库中获取相关上下文。

        Args:
            query: 搜索查询。
            max_results: 返回结果的最大数量。

        Returns:
            格式化后的相关文档内容字符串。
        """
        results = await self.vector_store.asimilarity_search(query=query, k=max_results, filter=self.filter)
        return self.prompt_family.pretty_print_docs(results)


class ContextCompressor:
    """压缩原始文档以提取相关上下文。

    使用嵌入相似度过滤文档片段，只返回与给定查询最相关的内容。

    Attributes:
        documents: 待压缩的文档列表。
        embeddings: 用于计算相似度的嵌入模型。
        max_results: 返回结果的最大数量。
        similarity_threshold: 入选所需的最低相似度分数。
    """

    def __init__(
        self,
        documents,
        embeddings,
        max_results: int = 5,
        similarity_threshold: float | None = None,
        prompt_family: type[PromptFamily] | PromptFamily = PromptFamily,
        **kwargs,
    ):
        """初始化 ContextCompressor。

        Args:
            documents: 待压缩的文档列表。
            embeddings: 嵌入模型实例。
            max_results: 返回结果的最大数量。
            similarity_threshold: 入选所需的最低相似度分数。
                未传入时回退到环境变量 SIMILARITY_THRESHOLD。
            prompt_family: 用于格式化输出的提示词家族。
            **kwargs: 其他关键字参数。
        """
        self.max_results = max_results
        self.documents = documents
        self.kwargs = kwargs
        self.embeddings = embeddings
        if similarity_threshold is None:
            similarity_threshold = float(os.environ.get("SIMILARITY_THRESHOLD", 0.35))
        self.similarity_threshold = similarity_threshold
        self.prompt_family = prompt_family

    def __get_contextual_retriever(self):
        """构建上下文压缩检索器流水线。

        Returns:
            配置了文本切分与嵌入过滤的 ContextualCompressionRetriever。
        """
        splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=100)
        relevance_filter = EmbeddingsFilter(embeddings=self.embeddings,
                                            similarity_threshold=self.similarity_threshold)
        pipeline_compressor = DocumentCompressorPipeline(
            transformers=[splitter, relevance_filter]
        )
        base_retriever = SearchAPIRetriever(
            pages=self.documents
        )
        contextual_retriever = ContextualCompressionRetriever(
            base_compressor=pipeline_compressor, base_retriever=base_retriever
        )
        return contextual_retriever

    async def async_get_context(self, query: str, max_results: int = 5, cost_callback=None) -> str:
        """异步地从文档中获取相关上下文。

        优化点：文档较少时跳过昂贵的压缩流水线。
        当文档本身已足够精炼时，直接使用而不再做嵌入过滤。

        Args:
            query: 搜索查询。
            max_results: 返回结果的最大数量。
            cost_callback: 可选回调，用于统计嵌入成本。

        Returns:
            格式化后的相关文档内容字符串。
        """
        # 优化：计算内容总长度
        total_chars = sum(len(str(doc.get('raw_content', ''))) for doc in self.documents)
        chunk_threshold = int(os.environ.get("COMPRESSION_THRESHOLD", "8000"))

        # 内容较少时跳过昂贵的压缩，直接返回
        if total_chars < chunk_threshold and len(self.documents) <= max_results:
            # 快速路径：无需压缩
            # 把抓取器/检索器字典的键映射为 pretty_print_docs 期望的元数据。
            # 原始字典用 `url`；SearchAPIRetriever / pretty_print 用 `source`。
            direct_docs = [
                Document(
                    page_content=doc.get('raw_content', '') or '',
                    metadata={
                        "title": doc.get("title", "") or "",
                        "source": doc.get("source") or doc.get("url") or "",
                    },
                )
                for doc in self.documents[:max_results]
            ]
            return self.prompt_family.pretty_print_docs(direct_docs, max_results)

        # 标准路径：内容较大时使用压缩
        compressed_docs = self.__get_contextual_retriever()
        if cost_callback:
            cost_callback(estimate_embedding_cost(model=OPENAI_EMBEDDING_MODEL, docs=self.documents))
        relevant_docs = await asyncio.to_thread(compressed_docs.invoke, query, **self.kwargs)
        return self.prompt_family.pretty_print_docs(relevant_docs, max_results)


class WrittenContentCompressor:
    """压缩之前已写好的内容章节。

    专用于从已写好的报告内容中找出相关章节，
    并保留章节标题与结构。

    Attributes:
        documents: 已写内容的章节列表。
        embeddings: 用于计算相似度的嵌入模型。
        similarity_threshold: 入选所需的最低相似度分数。
    """

    def __init__(self, documents, embeddings, similarity_threshold: float, **kwargs):
        """初始化 WrittenContentCompressor。

        Args:
            documents: 已写内容的章节列表。
            embeddings: 嵌入模型实例。
            similarity_threshold: 入选所需的最低相似度分数。
            **kwargs: 其他关键字参数。
        """
        self.documents = documents
        self.kwargs = kwargs
        self.embeddings = embeddings
        self.similarity_threshold = similarity_threshold

    def __get_contextual_retriever(self):
        """构建用于章节的上下文压缩检索器。

        Returns:
            配置为章节检索的 ContextualCompressionRetriever。
        """
        splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=100)
        relevance_filter = EmbeddingsFilter(embeddings=self.embeddings,
                                            similarity_threshold=self.similarity_threshold)
        pipeline_compressor = DocumentCompressorPipeline(
            transformers=[splitter, relevance_filter]
        )
        base_retriever = SectionRetriever(
            sections=self.documents
        )
        contextual_retriever = ContextualCompressionRetriever(
            base_compressor=pipeline_compressor, base_retriever=base_retriever
        )
        return contextual_retriever

    def __pretty_docs_list(self, docs, top_n: int) -> list[str]:
        """将文档格式化为标题/内容字符串列表。

        Args:
            docs: 待格式化的文档列表。
            top_n: 最多包含的文档数量。

        Returns:
            格式化后的文档字符串列表。
        """
        return [f"Title: {d.metadata.get('section_title')}\nContent: {d.page_content}\n" for i, d in enumerate(docs) if i < top_n]

    async def async_get_context(self, query: str, max_results: int = 5, cost_callback=None) -> list[str]:
        """异步地获取相关的已写内容章节。

        Args:
            query: 搜索查询。
            max_results: 返回结果的最大数量。
            cost_callback: 可选回调，用于统计嵌入成本。

        Returns:
            格式化后的章节字符串列表。
        """
        compressed_docs = self.__get_contextual_retriever()
        if cost_callback:
            cost_callback(estimate_embedding_cost(model=OPENAI_EMBEDDING_MODEL, docs=self.documents))
        relevant_docs = await asyncio.to_thread(compressed_docs.invoke, query, **self.kwargs)
        return self.__pretty_docs_list(relevant_docs, max_results)
