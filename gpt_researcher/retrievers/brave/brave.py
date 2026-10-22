# Brave 搜索检索器

# 依赖库
import logging
import os

import requests


class BraveSearch:
    """
    Brave Search API 检索器
    """

    def __init__(self, query, query_domains=None):
        """
        初始化 BraveSearch 对象
        Args:
            query:
        """
        self.query = query
        self.query_domains = query_domains or None
        self.api_key = self.get_api_key()
        self.logger = logging.getLogger(__name__)

    def get_api_key(self):
        """
        获取 Brave Search 的 API key
        Returns:

        """
        try:
            api_key = os.environ["BRAVE_API_KEY"]
        except Exception:
            raise Exception(
                "未找到 Brave Search API key。请设置 BRAVE_API_KEY 环境变量。"
            )
        return api_key

    def search(self, max_results=7) -> list[dict[str, str]]:
        """
        搜索查询
        Returns:

        """
        print("正在用查询 {0} 搜索……".format(self.query))
        """适用于使用 Brave Search API 的通用互联网搜索查询。"""

        url = "https://api.search.brave.com/res/v1/web/search"
        headers = {
            "X-Subscription-Token": self.api_key,
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
        }
        # TODO: 增加对查询域名的支持
        params = {
            "q": self.query,
            "count": min(max_results, 20),
        }

        try:
            response = requests.get(url, headers=headers, params=params, timeout=20)
            response.raise_for_status()
            search_results = response.json()
            results = search_results.get("web", {}).get("results", [])
        except Exception as e:
            self.logger.error(
                f"获取 Brave 搜索结果时出错：{e}。将返回空结果。"
            )
            return []

        search_results = []

        # 将结果归一化为与其他搜索 API 一致的格式
        for result in results:
            url = result.get("url")
            if not url:
                continue
            search_result = {
                "title": result.get("title", ""),
                "href": url,
                "body": result.get("description", ""),
            }
            search_results.append(search_result)

        return search_results
