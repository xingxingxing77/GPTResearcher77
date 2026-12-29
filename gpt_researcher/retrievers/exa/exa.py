import logging
import os

from ..utils import check_pkg
from ...tools.adapters.search import ErrorSignalMixin, RetrieverNotConfigured

logger = logging.getLogger(__name__)


class ExaSearch(ErrorSignalMixin):

    def __init__(self, query, query_domains=None):
        check_pkg("exa_py")
        from exa_py import Exa
        self.query = query
        self.api_key = self._retrieve_api_key()
        self.client = Exa(api_key=self.api_key)
        self.query_domains = query_domains or None
        self._reset_outcome()

    def _retrieve_api_key(self):
        api_key = os.environ.get("EXA_API_KEY")
        if not api_key:
            raise RetrieverNotConfigured("exa", "EXA_API_KEY")
        return api_key

    def search(
        self, max_results=10, use_autoprompt=False, search_type="neural", **filters
    ):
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
        results = self.client.get_contents(ids, **options)

        contents_response = []
        for result in results.results or []:
            result_id = getattr(result, "id", None)
            if result_id is None:
                continue
            content = getattr(result, "text", None) or ""
            contents_response.append({"id": result_id, "content": content})
        return contents_response
