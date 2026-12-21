import logging
import os

from ..utils import check_pkg
from ...tools.adapters.search import ErrorSignalMixin, RetrieverNotConfigured

logger = logging.getLogger(__name__)


class ExaSearch(ErrorSignalMixin):
    """
    Exa API 检索器
    """

    def __init__(self, query, query_domains=None):
        """
        初始化 ExaSearch 对象。
        Args:
            query: 搜索查询。
        """
        # exa_py 是可选依赖，因此需要校验
        check_pkg("exa_py")
        from exa_py import Exa
        self.query = query
        self.api_key = self._retrieve_api_key()
        self.client = Exa(api_key=self.api_key)
        self.query_domains = query_domains or None
        self._reset_outcome()

    def _retrieve_api_key(self):
        """
        从环境变量中获取 Exa API key。
        Returns:
            API key。
        Raises:
            Exception: 未找到 API key 时抛出。
        """
        api_key = os.environ.get("EXA_API_KEY")
        if not api_key:
            raise RetrieverNotConfigured("exa", "EXA_API_KEY")
        return api_key

    def search(
        self, max_results=10, use_autoprompt=False, search_type="neural", **filters
    ):
        """
        使用 Exa API 搜索查询。
        Args:
            max_results: 返回结果的最大数量。
            use_autoprompt: 是否使用自动提示。
            search_type: 搜索类型（如 "neural"、"keyword"）。
            **filters: 额外过滤条件（如时间范围、域名）。
        Returns:
            搜索结果列表。
        """
        self._reset_outcome()
        try:
            results = self.client.search(
                self.query,
                type=search_type,
                use_autoprompt=use_autoprompt,
                num_results=max_results,
                include_domains=self.query_domains,
                **filters
            )
        except Exception as e:
            logger.warning(f"执行 Exa 搜索时出错：{e}")
            return self._fail(e)

        search_response = []
        for result in results.results or []:
            href = getattr(result, "url", None)
            if not href:
                continue
            body = getattr(result, "text", None) or getattr(result, "summary", None) or ""
            search_response.append({"href": href, "body": body})
        return search_response or self._empty()

    def find_similar(self, url, exclude_source_domain=False, **filters):
        """
        使用 Exa API 查找与给定 URL 相似的文档。
        Args:
            url: 作为相似度基准的 URL。
            exclude_source_domain: 是否在结果中排除来源域名。
            **filters: 额外过滤条件。
        Returns:
            相似文档列表。
        """
        results = self.client.find_similar(
            url, exclude_source_domain=exclude_source_domain, **filters
        )

        similar_response = []
        for result in results.results or []:
            href = getattr(result, "url", None)
            if not href:
                continue
            body = getattr(result, "text", None) or getattr(result, "summary", None) or ""
            similar_response.append({"href": href, "body": body})
        return similar_response

    def get_contents(self, ids, **options):
        """
        使用 Exa API 获取指定 ID 的内容。
        Args:
            ids: 待获取的文档 ID。
            **options: 内容获取的额外选项。
        Returns:
            文档内容列表。
        """
        results = self.client.get_contents(ids, **options)

        contents_response = []
        for result in results.results or []:
            result_id = getattr(result, "id", None)
            if result_id is None:
                continue
            content = getattr(result, "text", None) or ""
            contents_response.append({"id": result_id, "content": content})
        return contents_response
