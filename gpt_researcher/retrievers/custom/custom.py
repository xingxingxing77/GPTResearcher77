import logging
from typing import Any, Dict, List
import requests
import os

from ...tools.adapters.search import ErrorSignalMixin, RetrieverNotConfigured

logger = logging.getLogger(__name__)


class CustomRetriever(ErrorSignalMixin):

    error_signal = True
    legacy_error_signal = True

    def __init__(self, query: str, query_domains=None):
        self.endpoint = os.getenv('RETRIEVER_ENDPOINT')
        if not self.endpoint:
            raise RetrieverNotConfigured("custom", "RETRIEVER_ENDPOINT")

        self.params = self._populate_params()
        self.query = query
        self._reset_outcome()

    def _populate_params(self) -> Dict[str, Any]:
        return {
            key[len('RETRIEVER_ARG_'):].lower(): value
            for key, value in os.environ.items()
            if key.startswith('RETRIEVER_ARG_')
        }

    def search(self, max_results: int = 5) -> List[Dict[str, Any]]:
        self._reset_outcome()
        try:
            response = requests.get(
                self.endpoint,
                params={**self.params, "query": self.query},
                timeout=20,
            )
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as e:
            logger.warning(f"获取搜索结果失败：{e}")
            return self._fail(e)

        if payload is None:
            return self._empty()
        if not isinstance(payload, list):
            return self._fail(
                "自定义检索器的响应必须是包含 "
                "{url, raw_content} 对象的 JSON 列表；实际得到 "
                f"{type(payload).__name__}"
            )
        if not payload:
            return self._empty()
        return payload
