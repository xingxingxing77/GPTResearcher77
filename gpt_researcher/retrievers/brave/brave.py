
import logging
import os

import requests

from ...tools.adapters.search import ErrorSignalMixin, RetrieverNotConfigured


class BraveSearch(ErrorSignalMixin):

    def __init__(self, query, query_domains=None):
        self.query = query
        self.query_domains = query_domains or None
        self.api_key = self.get_api_key()
        self.logger = logging.getLogger(__name__)
        self._reset_outcome()

    def get_api_key(self):
        api_key = os.environ.get("BRAVE_API_KEY")
        if not api_key:
            raise RetrieverNotConfigured("brave", "BRAVE_API_KEY")
        return api_key

    def search(self, max_results=7) -> list[dict[str, str]]:
        self._reset_outcome()
        print("正在用查询 {0} 搜索……".format(self.query))
        """适用于使用 Brave Search API 的通用互联网搜索查询。"""

        url = "https://api.search.brave.com/res/v1/web/search"
        headers = {
            "X-Subscription-Token": self.api_key,
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
        }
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
            return self._fail(e)

        if not results:
            return self._empty()

        search_results = []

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

        return search_results or self._empty()
