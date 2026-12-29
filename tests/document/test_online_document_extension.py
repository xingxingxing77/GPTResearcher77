
from gpt_researcher.document.online_document import OnlineDocumentLoader


def test_get_extension_lowercases_uppercase_suffix():
    assert OnlineDocumentLoader._get_extension("https://x.com/report.PDF") == ".pdf"
    assert OnlineDocumentLoader._get_extension("https://x.com/doc.DOCX") == ".docx"


def test_get_extension_strips_query_string():
    assert (
        OnlineDocumentLoader._get_extension("https://x.com/report.PDF?sig=abc&t=1")
        == ".pdf"
    )
    assert OnlineDocumentLoader._get_extension("https://x.com/a.pdf") == ".pdf"


def test_get_extension_no_extension():
    assert OnlineDocumentLoader._get_extension("https://x.com/page") == ""
