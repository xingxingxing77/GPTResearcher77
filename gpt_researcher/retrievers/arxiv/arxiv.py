import logging

import arxiv

from ...tools.adapters.search import ErrorSignalMixin

logger = logging.getLogger(__name__)


class ArxivSearch(ErrorSignalMixin):
    """
    Arxiv API 检索器
    """
    def __init__(self, query, sort='Relevance', query_domains=None):
        self.arxiv = arxiv
        self.query = query
        assert sort in ['Relevance', 'SubmittedDate'], "无效的排序条件"
        self.sort = arxiv.SortCriterion.SubmittedDate if sort == 'SubmittedDate' else arxiv.SortCriterion.Relevance
        self._reset_outcome()
        

    def search(self, max_results=5):
        """
        执行搜索
        :param query:
        :param max_results:
        :return:
        """

        self._reset_outcome()
        try:
            arxiv_gen = list(arxiv.Client().results(
                self.arxiv.Search(
                    query=self.query,  # +
                    max_results=max_results,
                    sort_by=self.sort,
                )))
        except Exception as e:
            logger.error(f"执行 Arxiv 搜索时出错：{e}")
            return self._fail(e)

        if not arxiv_gen:
            return self._empty()

        search_result = []

        for result in arxiv_gen:

            search_result.append({
                "title": result.title,
                "href": result.pdf_url,
                "body": result.summary,
            })
        
        return search_result or self._empty()
