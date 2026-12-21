"""GPT Researcher 的 GroundRoute 搜索检索器。

GroundRoute 会将每个查询分发到多个网页搜索引擎（Serper、Brave、
Exa、Tavily、Firecrawl、Perplexity），挑选满足质量要求的最便宜方案，
缓存重复查询并支持故障转移——对外表现为一个搜索 API。
"""

import logging
import os

import requests

try:
    from ...tools.adapters.search import ErrorSignalMixin, RetrieverNotConfigured
except ImportError:  # 直接按文件路径加载时（既有回归测试）的最小兜底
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


class GroundRouteSearch(ErrorSignalMixin):
    """GroundRoute 多引擎搜索检索器。"""

    def __init__(self, query, headers=None, topic="general", query_domains=None):
        self.query = query
        self.headers = headers or {}
        self.topic = topic
        self.base_url = "https://api.groundroute.ai/v1/search"
        self.api_key = self.get_api_key()
        self.query_domains = query_domains or None
        self._reset_outcome()

    def get_api_key(self):
        """从 headers 或环境变量中获取 GroundRoute API key。"""
        api_key = self.headers.get("groundroute_api_key") or os.environ.get("GROUNDROUTE_API_KEY")
        if not api_key:
            raise RetrieverNotConfigured("groundroute", "GROUNDROUTE_API_KEY")
        return api_key

    def search(self, max_results=7):
        """通过 GroundRoute 搜索。返回 [{"href": url, "body": content}, ...]。"""
        self._reset_outcome()
        try:
            response = requests.post(
                self.base_url,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json={"query": self.query, "max_results": max_results},
                timeout=20,
            )
            response.raise_for_status()
            payload = response.json()
        except Exception as e:
            logger.error(f"执行 GroundRoute 搜索时出错：{e}")
            return self._fail(e)

        if isinstance(payload, list):
            results = payload
        elif isinstance(payload, dict):
            results = payload.get("results", [])
        else:
            return self._empty()

        if not isinstance(results, list) or not results:
            return self._empty()

        normalized = []
        for r in results:
            if not isinstance(r, dict):
                continue
            href = r.get("url") or r.get("href") or r.get("link") or ""
            if not href:
                continue
            body = r.get("content") or r.get("snippet") or r.get("body") or ""
            normalized.append({"href": href, "body": body})
            if len(normalized) >= max_results:
                break
        return normalized or self._empty()
