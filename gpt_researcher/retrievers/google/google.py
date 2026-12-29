
import os
import requests
import json
import logging
from urllib.parse import urlencode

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


class GoogleSearch(ErrorSignalMixin):
    def __init__(self, query, headers=None, query_domains=None):
        self.query = query
        self.headers = headers or {}
        self.query_domains = query_domains or None
        self.api_key = self.headers.get("google_api_key") or self.get_api_key()
        self.cx_key = self.headers.get("google_cx_key") or self.get_cx_key()
        self._reset_outcome()

    def get_api_key(self):
        api_key = os.environ.get("GOOGLE_API_KEY")
        if not api_key:
            raise RetrieverNotConfigured("google", "GOOGLE_API_KEY")
        return api_key

    def get_cx_key(self):
        api_key = os.environ.get("GOOGLE_CX_KEY")
        if not api_key:
            raise RetrieverNotConfigured("google", "GOOGLE_CX_KEY")
        return api_key

    def search(self, max_results=7):
        self._reset_outcome()
        search_query = self.query
        if self.query_domains and len(self.query_domains) > 0:
            domain_query = " OR ".join([f"site:{domain}" for domain in self.query_domains])
            search_query = f"({domain_query}) {self.query}"

        print("Searching with query {0}...".format(search_query))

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
