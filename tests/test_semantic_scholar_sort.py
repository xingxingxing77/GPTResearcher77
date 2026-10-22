"""Semantic Scholar 排序条件大小写的回归测试。

``VALID_SORT_CRITERIA`` 保存的是 API 精确的驼峰值
（``citationCount``、``publicationDate``），且 ``__init__`` 会断言
传入值属于其中。但它随后存储的是 ``sort.lower()``，在作为 ``sort``
查询参数发出前就把 ``citationCount`` 破坏成 ``citationcount``。
Semantic Scholar API 要求使用驼峰形式。
"""

from gpt_researcher.retrievers.semantic_scholar.semantic_scholar import (
    SemanticScholarSearch,
)


def test_camelcase_sort_preserved():
    s = SemanticScholarSearch("anything", sort="citationCount")
    assert s.sort == "citationCount"


def test_publication_date_sort_preserved():
    s = SemanticScholarSearch("anything", sort="publicationDate")
    assert s.sort == "publicationDate"


def test_relevance_default_preserved():
    s = SemanticScholarSearch("anything")
    assert s.sort == "relevance"


def test_stored_sort_is_a_valid_api_value():
    # 无论存储什么，都必须能作為被 API 接受的排序条件往返一致。
    s = SemanticScholarSearch("anything", sort="citationCount")
    assert s.sort in SemanticScholarSearch.VALID_SORT_CRITERIA
