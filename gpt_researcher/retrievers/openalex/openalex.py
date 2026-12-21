import logging
import os
from typing import Dict, List, Optional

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


class OpenAlexSearch(ErrorSignalMixin):
    """
    OpenAlex API 检索器。

    OpenAlex（https://openalex.org）是一个开放的学术作品目录，
    默认使用无需 API key。

    可选环境变量：
    - OPENALEX_EMAIL: 将调用方加入 OpenAlex 的友好池，获得更稳定的
      限流（生产环境建议设置）。
    - OPENALEX_API_KEY: 认证访问，拥有更高的限流额度
      （可在 https://openalex.org/ 免费注册）。

    当前限流细节见 https://docs.openalex.org/how-to-use-the-api/rate-limits-and-authentication
    """

    BASE_URL = "https://api.openalex.org/works"
    VALID_SORT_CRITERIA = [
        "relevance_score:desc",
        "cited_by_count:desc",
        "publication_date:desc",
    ]

    def __init__(self, query: str, sort: str = "relevance_score:desc", query_domains=None):
        """
        使用查询和排序条件初始化 OpenAlexSearch 类。

        :param query: 搜索查询字符串。
        :param sort: 排序条件，取值为 VALID_SORT_CRITERIA 之一。
        """
        self.query = query
        assert sort in self.VALID_SORT_CRITERIA, f"无效的排序条件：{sort}"
        self.sort = sort
        self.email: Optional[str] = os.environ.get("OPENALEX_EMAIL")
        self.api_key: Optional[str] = os.environ.get("OPENALEX_API_KEY")
        self._reset_outcome()

    def search(self, max_results: int = 20) -> List[Dict[str, str]]:
        """
        在 OpenAlex 上执行搜索并返回结果。

        :param max_results: 最多返回的结果数量（单次请求上限 25）。
        :return: 包含每项作品 title、href 和 body 的字典列表。
        """
        self._reset_outcome()
        params = {
            "search": self.query,
            "per_page": min(max_results, 25),
            "sort": self.sort,
        }
        if self.email:
            params["mailto"] = self.email
        if self.api_key:
            params["api_key"] = self.api_key

        try:
            response = requests.get(self.BASE_URL, params=params, timeout=10)
            response.raise_for_status()
        except requests.RequestException as e:
            logger.error(f"访问 OpenAlex API 时出错：{e}")
            return self._fail(e)

        try:
            payload = response.json()
        except Exception as e:
            return self._fail(e)
        if not isinstance(payload, dict):
            return self._empty()
        results = payload.get("results", [])
        if not isinstance(results, list) or not results:
            return self._empty()

        search_result = []
        for result in results:
            if not isinstance(result, dict):
                continue
            title = result.get("title") or "No Title"
            href = self._pick_href(result)
            body = self._reconstruct_abstract(result.get("abstract_inverted_index"))

            if href:
                search_result.append(
                    {
                        "title": title,
                        "href": href,
                        "body": body or "Abstract not available",
                    }
                )

        return search_result or self._empty()

    @staticmethod
    def _pick_href(result: dict) -> Optional[str]:
        """
        优先使用开放获取的 PDF 链接，其次是 primary_location 中的落地页链接，
        最后回退到 OpenAlex 的作品 URL。
        """
        oa_location = result.get("best_oa_location") or {}
        pdf_url = oa_location.get("pdf_url")
        if pdf_url:
            return pdf_url

        primary = result.get("primary_location") or {}
        landing = primary.get("landing_page_url")
        if landing:
            return landing

        return result.get("id")

    @staticmethod
    def _reconstruct_abstract(inverted: Optional[dict]) -> Optional[str]:
        """
        OpenAlex 以倒排索引（单词 -> 位置）的形式返回摘要，
        这里重建原始文本。
        """
        if not inverted or not isinstance(inverted, dict):
            return None
        positions: List[tuple] = []
        for word, indexes in inverted.items():
            if not isinstance(indexes, (list, tuple)):
                continue
            for i in indexes:
                try:
                    positions.append((int(i), word))
                except (TypeError, ValueError):
                    continue
        if not positions:
            return None
        positions.sort(key=lambda x: x[0])
        return " ".join(word for _, word in positions)
