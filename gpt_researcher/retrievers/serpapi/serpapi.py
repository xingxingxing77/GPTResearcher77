
import os
import requests
import logging
import urllib.parse

import requests

try:
    from ...tools.adapters.search import ErrorSignalMixin, RetrieverNotConfigured
except ImportError:
    class RetrieverNotConfigured(Exception):
        def __init__(self, retriever="", hint=""):
            self.retriever, self.hint = retriever, hint
            super().__init__(f"检索器 {retriever} 未配置（缺 {hint}）" if hint else f"检索器 {retriever} 未配置")

    class ErrorSignalMixin:
        error_signal = True
        legacy_error_signal = False
        last_error = None
        last_outcome = None

        def _reset_outcome(self):
            self.last_error = None
            self.last_outcome = "ok"

        def _empty(self):
            self.last_error = None
            self.last_outcome = "empty"
            return []

        def _fail(self, error, *, outcome=None):
            status = getattr(getattr(error, "response", None), "status_code", None)
            if not isinstance(status, int):
                status = getattr(error, "code", None)
            self.last_error = {
                "type": type(error).__name__ if isinstance(error, BaseException) else "Error",
                "message": str(error)[:200],
                "status": status if isinstance(status, int) else None,
            }
            self.last_outcome = getattr(outcome, "value", outcome) or "failed"
            return []

logger = logging.getLogger(__name__)


class SerpApiSearch(ErrorSignalMixin):
    def __init__(self, query, query_domains=None):
        self.query = query
        self.query_domains = query_domains or None
        self.api_key = self.get_api_key()
        self._reset_outcome()

    def get_api_key(self):
        api_key = os.environ.get("SERPAPI_API_KEY")
        if not api_key:
            raise RetrieverNotConfigured("serpapi", "SERPAPI_API_KEY")
        return api_key

    def search(self, max_results=7):
        self._reset_outcome()
        print("SerpApiSearch: 正在用查询 {0} 搜索……".format(self.query))
        """适用于使用 SerpApi 的通用互联网搜索查询。"""

        url = "https://serpapi.com/search.json"

        search_query = self.query
        if self.query_domains:
            search_query += " site:" + " OR site:".join(self.query_domains)

        params = {
            "q": search_query,
            "api_key": self.api_key
        }
        encoded_url = url + "?" + urllib.parse.urlencode(params)
        search_response = []
        try:
            response = requests.get(encoded_url, timeout=10)
            status = getattr(response, "status_code", None)
            if isinstance(status, int) and not (200 <= status < 300):
                response.raise_for_status()
            search_results = response.json()
            if not search_results:
                return self._empty()
            results = search_results.get("organic_results") or []
            if not results:
                return self._empty()
            results_processed = 0
            for result in results:
                if results_processed >= max_results:
                    break
                link = result.get("link")
                if not link:
                    continue
                if "youtube.com" in link:
                    continue
                search_result = {
                    "title": result.get("title", ""),
                    "href": link,
                    "body": result.get("snippet", ""),
                }
                search_response.append(search_result)
                results_processed += 1
        except Exception as e:
            logger.warning(f"错误：{e}。获取来源失败，将返回空结果。")
            return self._fail(e)

        return search_response or self._empty()
