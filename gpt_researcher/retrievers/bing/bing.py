
import os
import requests
import json
import logging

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


class BingSearch(ErrorSignalMixin):

    def __init__(self, query, query_domains=None):
        self.query = query
        self.query_domains = query_domains or None
        self.api_key = self.get_api_key()
        self.logger = logging.getLogger(__name__)
        self._reset_outcome()

    def get_api_key(self):
        api_key = os.environ.get("BING_API_KEY")
        if not api_key:
            raise RetrieverNotConfigured("bing", "BING_API_KEY")
        return api_key

    def search(self, max_results=7) -> list[dict[str]]:
        self._reset_outcome()
        print("正在用查询 {0} 搜索……".format(self.query))
        """适用于使用 Bing API 的通用互联网搜索查询。"""

        url = "https://api.bing.microsoft.com/v7.0/search"

        headers = {
            'Ocp-Apim-Subscription-Key': self.api_key,
            'Content-Type': 'application/json'
        }
        params = {
            "responseFilter": "Webpages",
            "q": self.query,
            "count": max_results,
            "setLang": "en-GB",
            "textDecorations": False,
            "textFormat": "HTML",
            "safeSearch": "Strict"
        }

        try:
            resp = requests.get(url, headers=headers, params=params)
            if resp is None:
                return self._fail("Bing 未返回响应")
            status = getattr(resp, "status_code", None)
            if isinstance(status, int) and not (200 <= status < 300):
                resp.raise_for_status()
            search_results = json.loads(resp.text)
            results = search_results.get("webPages", {}).get("value", [])
        except Exception as e:
            self.logger.error(
                f"解析 Bing 搜索结果时出错：{e}。将返回空结果。")
            return self._fail(e)
        if not results:
            self.logger.warning(f"查询 {self.query} 未找到任何搜索结果")
            return self._empty()

        search_response = []
        for result in results:
            url = result.get("url", "")
            if "youtube.com" in url:
                continue
            search_response.append({
                "title": result.get("name", ""),
                "href": url,
                "body": result.get("snippet", ""),
            })

        return search_response or self._empty()
