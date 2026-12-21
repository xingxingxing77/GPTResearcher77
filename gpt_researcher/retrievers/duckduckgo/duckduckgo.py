import logging
from itertools import islice

from ..utils import check_pkg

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


class Duckduckgo(ErrorSignalMixin):
    """
    Duckduckgo API 检索器
    """
    def __init__(self, query, query_domains=None):
        check_pkg('ddgs')
        from ddgs import DDGS
        self.ddg = DDGS()
        self.query = query
        self.query_domains = query_domains or None
        self._reset_outcome()

    def search(self, max_results=5):
        """
        执行搜索，并将 ddgs 的返回结构归一化为其他检索器共用的
        ``{href, body, title?}`` 结构。

        ``ddgs`` 过去返回带 ``href``/``body`` 键的字典；较新版本改为
        ``link``/``url`` 与 ``body``/``snippet``/``description``。
        下游研究步骤依赖 ``href``，若原样返回 ddgs 的结构会触发 KeyError，
        或导致来源被跳过。
        """
        self._reset_outcome()
        # TODO: 增加对查询域名的支持
        try:
            search_response = self.ddg.text(self.query, region='wt-wt', max_results=max_results)
        except Exception as e:
            logger.warning(f"错误：{e}。获取来源失败，将返回空结果。")
            return self._fail(e)

        if not search_response:
            return self._empty()

        normalized = []
        for result in search_response:
            if not isinstance(result, dict):
                continue
            href = (
                result.get("href")
                or result.get("link")
                or result.get("url")
                or ""
            )
            if not href:
                continue
            body = (
                result.get("body")
                or result.get("snippet")
                or result.get("description")
                or ""
            )
            item = {"href": href, "body": body}
            title = result.get("title")
            if title:
                item["title"] = title
            normalized.append(item)

        # 即使客户端忽略了 max_results，也要保留调用方要求的数量。
        return list(islice(normalized, max_results)) or self._empty()
