"""GPT Researcher 的 fastCRW API 搜索检索器。

本模块提供 CRWRetriever 类，用于通过 fastCRW 执行网络搜索。
fastCRW 是兼容 Firecrawl 的网页数据引擎（单二进制，可自托管或使用托管云）。
"""

import json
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


class CRWRetriever(ErrorSignalMixin):
    """
    fastCRW API 检索器
    """

    def __init__(self, query, headers=None, topic="general", query_domains=None):
        """
        初始化 CRWRetriever 对象。

        Args:
            query (str): 搜索查询字符串。
            headers (dict, optional): 请求中附带的额外请求头，默认为 None。
            topic (str, optional): 搜索主题，默认为 "general"。
            query_domains (list, optional): 搜索限定的域名列表，默认为 None。
        """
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
        """
        获取 fastCRW 的 API key
        Args:
            headers (dict): 传给检索器的请求头。
        Returns:

        """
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
        """
        获取 fastCRW 的基础 URL，支持自托管覆盖。

        默认为托管云 https://fastcrw.com/api。可通过环境变量 CRW_API_URL
        （或请求头 crw_api_url）指向自托管服务器。
        Args:
            headers (dict): 传给检索器的请求头。
        Returns:
            基础 URL（不含末尾斜杠）。
        """
        base_url = headers.get("crw_api_url") or os.environ.get(
            "CRW_API_URL", "https://fastcrw.com/api"
        )
        return base_url.rstrip("/")

    def _search(self, query: str, max_results: int = 10) -> dict:
        """
        内部搜索方法，负责向 API 发送请求。
        """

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
        # 若 HTTP 请求返回非成功状态码，这里会抛出 HTTPError
        response.raise_for_status()
        results = response.json()
        # fastCRW 将响应包裹在 {success, error, data} 信封中。
        if results.get("success") is False:
            raise Exception(results.get("error", "fastCRW API 搜索失败。"))
        return results

    def search(self, max_results=10):
        """
        搜索查询
        Returns:

        """
        self._reset_outcome()
        try:
            # 搜索查询
            results = self._search(self.query, max_results=max_results)
            sources = results.get("data") or []
            if not sources:
                return self._empty()
            # 返回结果。缺少 "url" 的来源无法使用，直接跳过，
            # 而不是抛出 KeyError 丢弃整批结果。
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
