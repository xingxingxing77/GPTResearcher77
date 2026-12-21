# SearchApi 检索器

# 依赖库
import os
import requests
import logging
import urllib.parse

from ...tools.adapters.search import ErrorSignalMixin, RetrieverNotConfigured

logger = logging.getLogger(__name__)


class SearchApiSearch(ErrorSignalMixin):
    """
    SearchApi 检索器
    """
    def __init__(self, query, query_domains=None):
        """
        初始化 SearchApiSearch 对象
        Args:
            query:
        """
        self.query = query
        self.api_key = self.get_api_key()
        self._reset_outcome()

    def get_api_key(self):
        """
        获取 SearchApi 的 API key
        Returns:

        """
        api_key = os.environ.get("SEARCHAPI_API_KEY")
        if not api_key:
            raise RetrieverNotConfigured("searchapi", "SEARCHAPI_API_KEY")
        return api_key

    def search(self, max_results=7):
        """
        搜索查询
        Returns:

        """
        self._reset_outcome()
        print("SearchApiSearch: 正在用查询 {0} 搜索……".format(self.query))
        """适用于使用 SearchApi 的通用互联网搜索查询。"""


        url = "https://www.searchapi.io/api/v1/search"
        params = {
            "q": self.query,
            "engine": "google",
        }

        headers = {
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {self.api_key}',
            'X-SearchApi-Source': 'gpt-researcher'
        }

        encoded_url = url + "?" + urllib.parse.urlencode(params)
        search_response = []

        try:
            response = requests.get(encoded_url, headers=headers, timeout=20)
            response.raise_for_status()
            search_results = response.json()
            if not search_results:
                return self._empty()
            results = search_results.get("organic_results") or []
            results_processed = 0
            for result in results:
                # 跳过 youtube 结果
                if "youtube.com" in result["link"]:
                    continue
                if results_processed >= max_results:
                    break
                search_result = {
                    "title": result["title"],
                    "href": result["link"],
                    "body": result["snippet"],
                }
                search_response.append(search_result)
                results_processed += 1
        except Exception as e:
            logger.warning(f"错误：{e}。获取来源失败，将返回空结果。")
            return self._fail(e)

        return search_response or self._empty()
