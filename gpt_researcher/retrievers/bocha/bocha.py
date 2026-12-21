# BoCha 搜索检索器

# 依赖库
import os
import requests
import json
import logging

from ...tools.adapters.search import ErrorSignalMixin, RetrieverNotConfigured


class BoChaSearch(ErrorSignalMixin):
    """
    BoCha 搜索检索器
    """

    def __init__(self, query, query_domains=None):
        """
        初始化 BoChaSearch 对象
        Args:
            query:
        """
        self.query = query
        self.query_domains = query_domains or None
        api_key = os.environ.get("BOCHA_API_KEY")
        if not api_key:
            raise RetrieverNotConfigured("bocha", "BOCHA_API_KEY")
        self.api_key = api_key
        self._reset_outcome()

    def search(self, max_results=7) -> list[dict[str]]:
        """
        搜索查询
        Returns:

        """
        self._reset_outcome()
        url = 'https://api.bochaai.com/v1/web-search'
        headers = {
            'Authorization': f'Bearer {self.api_key}',  # 请替换为你的API密钥
            'Content-Type': 'application/json'
        }
        data = {
            "query": self.query,
            "freshness": "noLimit",  # 搜索的时间范围，
            "summary": True,  # 是否返回长文本摘要
            "count": max_results
        }

        try:
            response = requests.post(url, headers=headers, json=data, timeout=10)
            response.raise_for_status()
            json_response = response.json()
        except (requests.RequestException, ValueError) as e:
            logging.getLogger(__name__).warning(
                f"错误：{e}。获取来源失败，将返回空结果。"
            )
            return self._fail(e)

        # BoCha 响应结构为 data.webPages.value；出错或返回空载荷时其中任一层
        # 都可能缺失，因此逐层防御性取值，避免整轮研究因 KeyError 中断。
        results = (
            ((json_response or {}).get("data") or {}).get("webPages") or {}
        ).get("value") or []
        if not results:
            return self._empty()
        search_results = []

        # 将结果归一化为与其他搜索 API 一致的格式
        for result in results:
            search_results.append(
                {
                    "title": result.get("name", ""),
                    "href": result.get("url", ""),
                    "body": result.get("snippet", ""),
                }
            )

        return search_results or self._empty()
