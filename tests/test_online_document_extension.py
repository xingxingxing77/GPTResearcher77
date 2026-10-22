"""OnlineDocumentLoader._get_extension 大小写处理的回归测试。"""

from gpt_researcher.document.online_document import OnlineDocumentLoader


def test_get_extension_lowercases_uppercase_suffix():
    # loader 字典的键是小写的（"pdf"、"docx"）；大写的 URL 扩展名
    # 必须被归一化，才能选中正确的 loader，而不是静默落入
    # 不支持的分支。
    assert OnlineDocumentLoader._get_extension("https://x.com/report.PDF") == ".pdf"
    assert OnlineDocumentLoader._get_extension("https://x.com/doc.DOCX") == ".docx"


def test_get_extension_strips_query_string():
    # 签名 CDN/S3 链接会在真实扩展名之后带查询串。
    assert (
        OnlineDocumentLoader._get_extension("https://x.com/report.PDF?sig=abc&t=1")
        == ".pdf"
    )
    assert OnlineDocumentLoader._get_extension("https://x.com/a.pdf") == ".pdf"


def test_get_extension_no_extension():
    assert OnlineDocumentLoader._get_extension("https://x.com/page") == ""
