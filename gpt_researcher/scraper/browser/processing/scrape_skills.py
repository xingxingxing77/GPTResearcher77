from langchain_community.document_loaders import PyMuPDFLoader
from langchain_community.retrievers import ArxivRetriever


def scrape_pdf_with_pymupdf(url) -> str:
    """使用 pymupdf 抓取 PDF

    Args:
        url (str): 待抓取 PDF 的地址

    Returns:
        str: 从 PDF 中抓取到的文本
    """
    loader = PyMuPDFLoader(url)
    doc = loader.load()
    return str(doc)


def scrape_pdf_with_arxiv(query) -> str:
    """使用 arxiv 抓取 PDF
    默认文档长度 70000，约 15 页；传 None 表示不限制

    Args:
        query (str): 待搜索的查询

    Returns:
        str: 从 PDF 中抓取到的文本
    """
    retriever = ArxivRetriever(load_max_docs=2, doc_content_chars_max=None)
    docs = retriever.get_relevant_documents(query=query)
    return docs[0].page_content