"""回归测试：SearchAPIRetriever 必须容忍 raw_content=None。

抓取器会把抓取失败页面的 ``raw_content`` 置为 ``None``。
对 ``None`` 切片会抛 ``TypeError``，因此检索器必须把缺失或为 None 的
``raw_content`` 转为空字符串。
"""

from gpt_researcher.retrieval.context_retriever import SearchAPIRetriever


def test_none_raw_content_yields_empty_page_content():
    retriever = SearchAPIRetriever(
        pages=[{"raw_content": None, "title": "t", "url": "https://u.example"}]
    )
    docs = retriever.invoke("q")
    assert len(docs) == 1
    assert docs[0].page_content == ""
    assert docs[0].metadata["source"] == "https://u.example"


def test_present_raw_content_is_preserved():
    retriever = SearchAPIRetriever(
        pages=[{"raw_content": "hello world", "title": "t", "url": "u"}]
    )
    docs = retriever.invoke("q")
    assert docs[0].page_content == "hello world"


def test_missing_raw_content_key_yields_empty():
    retriever = SearchAPIRetriever(pages=[{"title": "t", "url": "u"}])
    docs = retriever.invoke("q")
    assert docs[0].page_content == ""
