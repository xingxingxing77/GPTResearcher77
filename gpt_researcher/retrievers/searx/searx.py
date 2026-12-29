import os
import json
import logging
import requests
from typing import List, Dict
from urllib.parse import urljoin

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


class SearxSearch(ErrorSignalMixin):
    def __init__(self, query: str, query_domains=None):
        self.query = query
        self.query_domains = query_domains or None
        self.base_url = self.get_searxng_url()
        self._reset_outcome()

    def get_searxng_url(self) -> str:
        base_url = os.environ.get("SEARX_URL")
        if not base_url:
            raise RetrieverNotConfigured("searx", "SEARX_URL")
        if not base_url.endswith('/'):
            base_url += '/'
        return base_url

    def search(self, max_results: int = 10) -> List[Dict[str, str]]:
        self._reset_outcome()
        search_url = urljoin(self.base_url, "search")
        params = {
            'q': self.query,
            'format': 'json'
        }

        try:
            response = requests.get(
                search_url,
                params=params,
                headers={'Accept': 'application/json'}
            )
            response.raise_for_status()
            results = response.json()
        except requests.exceptions.RequestException as e:
            logger.error(f"查询 SearxNG 时出错：{str(e)}")
            return self._fail(e)
        except json.JSONDecodeError as e:
            logger.error("解析 SearxNG 响应时出错")
            return self._fail(e)

        if not isinstance(results, dict):
            return self._empty()

        search_response = []
        raw_results = results.get('results', [])
        if not isinstance(raw_results, list) or not raw_results:
            return self._empty()

        for result in raw_results:
            if not isinstance(result, dict):
                continue
            href = result.get('url') or result.get('href') or ''
            if not href:
                continue
            search_response.append({
                "href": href,
                "body": result.get('content') or result.get('snippet') or '',
            })
            if len(search_response) >= max_results:
                break

        return search_response or self._empty()
