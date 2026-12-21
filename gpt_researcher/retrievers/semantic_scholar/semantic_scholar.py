import logging
from typing import Dict, List

import requests

from ...tools.adapters.search import ErrorSignalMixin

logger = logging.getLogger(__name__)


class SemanticScholarSearch(ErrorSignalMixin):
    """
    Semantic Scholar API 检索器
    """

    BASE_URL = "https://api.semanticscholar.org/graph/v1/paper/search"
    VALID_SORT_CRITERIA = ["relevance", "citationCount", "publicationDate"]

    def __init__(self, query: str, sort: str = "relevance", query_domains=None):
        """
        使用查询和排序条件初始化 SemanticScholarSearch 类。

        :param query: 搜索查询字符串
        :param sort: 排序条件（'relevance'、'citationCount'、'publicationDate'）
        """
        self.query = query
        assert sort in self.VALID_SORT_CRITERIA, "无效的排序条件"
        # 保留原样的（驼峰式）排序值。Semantic Scholar API 要求
        # ``citationCount`` / ``publicationDate`` 保持原样；转小写后会变成
        # ``citationcount`` / ``publicationdate``，API 会拒绝或静默忽略。
        self.sort = sort
        self._reset_outcome()

    def search(self, max_results: int = 20) -> List[Dict[str, str]]:
        """
        在 Semantic Scholar 上执行搜索并返回结果。

        :param max_results: 最多返回的结果数量
        :return: 包含每篇论文 title、href 和 body 的字典列表
        """
        self._reset_outcome()
        params = {
            "query": self.query,
            "limit": max_results,
            "fields": "title,abstract,url,venue,year,authors,isOpenAccess,openAccessPdf",
            "sort": self.sort,
        }

        try:
            response = requests.get(self.BASE_URL, params=params)
            response.raise_for_status()
        except requests.RequestException as e:
            logger.error(f"访问 Semantic Scholar API 时出错：{e}")
            return self._fail(e)

        try:
            payload = response.json()
        except Exception as e:
            return self._fail(e)
        if not isinstance(payload, dict):
            return self._empty()
        results = payload.get("data") or []
        if not isinstance(results, list) or not results:
            return self._empty()

        search_result = []
        for result in results:
            if not isinstance(result, dict):
                continue
            pdf = result.get("openAccessPdf")
            if not (result.get("isOpenAccess") and isinstance(pdf, dict)):
                continue
            href = pdf.get("url") or ""
            if not href:
                continue
            search_result.append(
                {
                    "title": result.get("title") or "No Title",
                    "href": href,
                    "body": result.get("abstract") or "Abstract not available",
                }
            )

        return search_result or self._empty()
