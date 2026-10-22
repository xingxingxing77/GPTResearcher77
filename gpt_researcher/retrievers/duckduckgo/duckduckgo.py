from itertools import islice
from ..utils import check_pkg


class Duckduckgo:
    """
    Duckduckgo API 检索器
    """
    def __init__(self, query, query_domains=None):
        check_pkg('ddgs')
        from ddgs import DDGS
        self.ddg = DDGS()
        self.query = query
        self.query_domains = query_domains or None

    def search(self, max_results=5):
        """
        执行搜索，并将 ddgs 的返回结构归一化为其他检索器共用的
        ``{href, body, title?}`` 结构。

        ``ddgs`` 过去返回带 ``href``/``body`` 键的字典；较新版本改为
        ``link``/``url`` 与 ``body``/``snippet``/``description``。
        下游研究步骤依赖 ``href``，若原样返回 ddgs 的结构会触发 KeyError，
        或导致来源被跳过。
        """
        # TODO: 增加对查询域名的支持
        try:
            search_response = self.ddg.text(self.query, region='wt-wt', max_results=max_results)
        except Exception as e:
            print(f"错误：{e}。获取来源失败，将返回空结果。")
            search_response = []

        if not search_response:
            return []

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
        return list(islice(normalized, max_results))
