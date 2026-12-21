# Tavily API 检索器

# 依赖库
import os
import requests
import json
import logging
from urllib.parse import urlencode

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


class GoogleSearch(ErrorSignalMixin):
    """
    Google API 检索器
    """
    def __init__(self, query, headers=None, query_domains=None):
        """
        初始化 GoogleSearch 对象
        Args:
            query:
        """
        self.query = query
        self.headers = headers or {}
        self.query_domains = query_domains or None
        self.api_key = self.headers.get("google_api_key") or self.get_api_key()  # 使用传入的 api_key，否则回退到环境变量
        self.cx_key = self.headers.get("google_cx_key") or self.get_cx_key()  # 使用传入的 cx_key，否则回退到环境变量
        self._reset_outcome()

    def get_api_key(self):
        """
        获取 Google API key
        Returns:

        """
        # 获取 API key
        api_key = os.environ.get("GOOGLE_API_KEY")
        if not api_key:
            raise RetrieverNotConfigured("google", "GOOGLE_API_KEY")
        return api_key

    def get_cx_key(self):
        """
        获取 Google CX key
        Returns:

        """
        # 获取 API key
        api_key = os.environ.get("GOOGLE_CX_KEY")
        if not api_key:
            raise RetrieverNotConfigured("google", "GOOGLE_CX_KEY")
        return api_key

    def search(self, max_results=7):
        """
        使用 Google Custom Search API 搜索查询，可选限定到指定域名
        Returns:
            list: 含 title、href 和 body 的搜索结果列表
        """
        self._reset_outcome()
        # 如指定了域名限制，则构建带限制的查询
        search_query = self.query
        if self.query_domains and len(self.query_domains) > 0:
            domain_query = " OR ".join([f"site:{domain}" for domain in self.query_domains])
            search_query = f"({domain_query}) {self.query}"

        print("Searching with query {0}...".format(search_query))

        # 对每个参数做 URL 编码。直接拼接原始查询会让含保留字符的搜索出错
        # （例如 "AT&T" 中的 "&" 会多出一个参数，"#" 会截断查询）。
        query_string = urlencode(
            {
                "key": self.api_key,
                "cx": self.cx_key,
                "q": search_query,
                "start": 1,
            }
        )
        url = f"https://www.googleapis.com/customsearch/v1?{query_string}"
        try:
            resp = requests.get(url)
        except Exception as e:
            return self._fail(e)

        if resp is None:
            return self._fail("Google 未返回响应")
        status = getattr(resp, "status_code", None)
        if isinstance(status, int) and not (200 <= status < 300):
            error = requests.HTTPError(f"HTTP {status}")
            error.response = resp
            return self._fail(error)
        try:
            search_results = json.loads(resp.text)
        except Exception as e:
            return self._fail(e)
        if not isinstance(search_results, dict):
            return self._empty()

        results = search_results.get("items", []) or []
        if not results:
            return self._empty()
        search_response = []

        # 将结果归一化为与其他搜索 API 一致的格式。
        # 使用 .get，避免缺失 title/snippet 时丢掉有效链接；
        # 非字典行和空链接直接跳过。
        for result in results:
            if not isinstance(result, dict):
                continue
            link = result.get("link") or ""
            if not link or "youtube.com" in link:
                continue
            search_response.append(
                {
                    "title": result.get("title") or "",
                    "href": link,
                    "body": result.get("snippet") or "",
                }
            )

        return search_response[:max_results] or self._empty()
