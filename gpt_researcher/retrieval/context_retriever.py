import os
from enum import Enum
from typing import Any, Dict, List, Optional

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever

# 每个文档参与嵌入的 raw_content 最大字符数。
# 大文档（如抓取到的 PDF）若一次性发送所有片段，可能超出嵌入 API 的 token 限制
# （例如 OpenAI 单次请求 300 000 token 的上限）。
# 默认 50 000 字符（约 12 500 token）；可通过环境变量 MAX_CONTENT_CHARS 覆盖。
_MAX_CONTENT_CHARS = int(os.environ.get("MAX_CONTENT_CHARS", 50000))


class SearchAPIRetriever(BaseRetriever):
    """搜索 API 检索器。"""
    pages: List[Dict] = []

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> List[Document]:

        docs = [
            Document(
                # ``raw_content`` 可能显式为 None（抓取失败的页面会被置为
                # None），而对 None 做切片会抛 TypeError。截断前先转为字符串。
                page_content=(page.get("raw_content") or "")[:_MAX_CONTENT_CHARS],
                metadata={
                    "title": page.get("title", ""),
                    "source": page.get("url", ""),
                },
            )
            for page in self.pages
        ]

        return docs

class SectionRetriever(BaseRetriever):
    """
    SectionRetriever：
    该类用于检索章节内容，同时避免重复的子主题。
    """
    sections: List[Dict] = []
    """
    sections 示例：
    [
        {
            "section_title": "Example Title",
            "written_content": "Example content"
        },
        ...
    ]
    """
    
    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> List[Document]:

        docs = [
            Document(
                page_content=page.get("written_content", ""),
                metadata={
                    "section_title": page.get("section_title", ""),
                },
            )
            for page in self.sections  # 将 'self.pages' 改为 'self.sections'
        ]

        return docs