"""GPT Researcher 的上下文管理技能。

本模块提供 ContextManager 类，负责研究查询的上下文检索、压缩与相似度匹配。
"""

import asyncio
from typing import Dict, List, Optional, Set

from ..actions.utils import stream_output
from ..context.compression import (
    ContextCompressor,
    VectorstoreCompressor,
    WrittenContentCompressor,
)


class ContextManager:
    """管理研究过程中的上下文检索与压缩。

    该类负责根据查询查找相似内容、管理来自各类来源的上下文，
    并对内容进行压缩以提升处理效率。

    Attributes:
        researcher: 所属的 GPTResearcher 实例。
    """

    def __init__(self, researcher):
        """初始化 ContextManager。

        Args:
            researcher: 拥有该管理器的 GPTResearcher 实例。
        """
        self.researcher = researcher

    async def get_similar_content_by_query(self, query: str, pages: list) -> str:
        """根据查询从页面列表中获取相似内容。

        Args:
            query: 用于查找相似内容的搜索查询。
            pages: 待检索的页面内容列表。

        Returns:
            压缩后的相关内容上下文字符串。
        """
        if self.researcher.verbose:
            await stream_output(
                "logs",
                "fetching_query_content",
                f"📚 正在根据查询获取相关内容：{query}……",
                self.researcher.websocket,
            )

        context_compressor = ContextCompressor(
            documents=pages,
            embeddings=self.researcher.memory.get_embeddings(),
            similarity_threshold=getattr(self.researcher.cfg, "similarity_threshold", None),
            prompt_family=self.researcher.prompt_family,
            **self.researcher.kwargs
        )
        return await context_compressor.async_get_context(
            query=query, max_results=10, cost_callback=self.researcher.add_costs
        )

    async def get_similar_content_by_query_with_vectorstore(self, query: str, filter: dict | None) -> str:
        """根据查询从向量库中获取相似内容。

        Args:
            query: 用于查找相似内容的搜索查询。
            filter: 可选的向量库查询过滤字典。

        Returns:
            从向量库压缩得到的相关内容上下文字符串。
        """
        if self.researcher.verbose:
            await stream_output(
                "logs",
                "fetching_query_format",
                f" 正在根据查询获取相关内容：{query}……",
                self.researcher.websocket,
                )
        vectorstore_compressor = VectorstoreCompressor(
            self.researcher.vector_store, filter=filter, prompt_family=self.researcher.prompt_family,
            **self.researcher.kwargs
        )
        return await vectorstore_compressor.async_get_context(query=query, max_results=8)

    async def get_similar_written_contents_by_draft_section_titles(
        self,
        current_subtopic: str,
        draft_section_titles: List[str],
        written_contents: List[Dict],
        max_results: int = 10
    ) -> List[str]:
        """根据草稿章节标题获取相似的已写内容。

        搜索与当前子主题和草稿章节标题相匹配的、之前已写好的内容。

        Args:
            current_subtopic: 当前正在撰写的子主题。
            draft_section_titles: 草稿章节标题字符串列表。
            written_contents: 之前已写内容的字典列表。
            max_results: 返回结果的最大数量。

        Returns:
            相关的已写内容字符串列表。
        """
        all_queries = [current_subtopic] + draft_section_titles

        async def process_query(query: str) -> Set[str]:
            return set(await self.__get_similar_written_contents_by_query(query, written_contents, **self.researcher.kwargs))

        results = await asyncio.gather(*[process_query(query) for query in all_queries])
        relevant_contents = set().union(*results)
        relevant_contents = list(relevant_contents)[:max_results]

        return relevant_contents

    async def __get_similar_written_contents_by_query(
        self,
        query: str,
        written_contents: List[Dict],
        similarity_threshold: float = 0.5,
        max_results: int = 10
    ) -> List[str]:
        """获取单个查询对应的相似已写内容。

        Args:
            query: 用于查找相似内容的查询。
            written_contents: 已写内容的字典列表。
            similarity_threshold: 最低相似度分数阈值。
            max_results: 返回结果的最大数量。

        Returns:
            相似已写内容的字符串列表。
        """
        if self.researcher.verbose:
            await stream_output(
                "logs",
                "fetching_relevant_written_content",
                f"🔎 正在根据查询获取相关已写内容：{query}……",
                self.researcher.websocket,
            )

        written_content_compressor = WrittenContentCompressor(
            documents=written_contents,
            embeddings=self.researcher.memory.get_embeddings(),
            similarity_threshold=similarity_threshold,
            **self.researcher.kwargs
        )
        return await written_content_compressor.async_get_context(
            query=query, max_results=max_results, cost_callback=self.researcher.add_costs
        )
