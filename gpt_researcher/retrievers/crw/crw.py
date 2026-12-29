
import json
import logging
import os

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


class CRWRetriever(ErrorSignalMixin):

    def __init__(self, query, headers=None, topic="general", query_domains=None):
        input_headers = headers or {}
        self.query = query
        self.topic = topic
        self.base_url = self.get_base_url(input_headers)
        self.api_key = self.get_api_key(input_headers)
        self.headers = {
            "Content-Type": "application/json",
        }
        if self.api_key:
            self.headers["Authorization"] = f"Bearer {self.api_key}"
        self.query_domains = query_domains or None
        self._reset_outcome()

    def get_api_key(self, headers):
        api_key = headers.get("crw_api_key")
        if not api_key:
            try:
                api_key = os.environ["CRW_API_KEY"]
            except KeyError:
                logger.warning(
                    "未找到 CRW API key，已置空。若需要检索器，请设置 CRW_API_KEY 环境变量。"
                )
                return ""
        return api_key

    def get_base_url(self, headers):
        base_url = headers.get("crw_api_url") or os.environ.get(
            "CRW_API_URL", "https://fastcrw.com/api"
        )
        return base_url.rstrip("/")

    def _search(self, query: str, max_results: int = 10) -> dict:

        data = {
            "query": query,
            "limit": max_results,
        }

        response = requests.post(
            f"{self.base_url}/v1/search",
            data=json.dumps(data),
            headers=self.headers,
            timeout=100,
        )
        response.raise_for_status()
        results = response.json()
        if results.get("success") is False:
            raise Exception(results.get("error", "fastCRW API 搜索失败。"))
        return results

    def search(self, max_results=10):
        self._reset_outcome()
        try:
            results = self._search(self.query, max_results=max_results)
            sources = results.get("data") or []
            if not sources:
                return self._empty()
            search_response = [
                {
                    "href": obj["url"],
                    "body": obj.get("markdown") or obj.get("description", ""),
                }
                for obj in sources
                if obj.get("url")
            ]
        except Exception as e:
            logger.warning(f"错误：{e}。获取来源失败，将返回空结果。")
            return self._fail(e)
        return search_response or self._empty()
