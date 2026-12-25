"""BrowserScraper 中 PDF URL 识别的回归测试。

原抓取路径使用 ``self.url.endswith(".pdf")``，它：
  * 会漏掉带查询串/锚点的链接（形如
    ``https://host/doc.pdf?sig=...`` 的签名 CDN/S3 链接非常常见），且
  * 区分大小写，因此 ``.PDF`` 无法被识别。

这些测试通过 ``_is_pdf_url`` 辅助函数锁定修正后的行为。
"""

from gpt_researcher.scraper.browser.browser import _is_pdf_url


def test_plain_pdf_url_detected():
    assert _is_pdf_url("https://example.com/file.pdf") is True


def test_pdf_with_query_string_detected():
    # 签名 CDN / S3 链接把签名放在查询串里。
    assert _is_pdf_url("https://cdn.example.com/doc.pdf?sig=abc123&exp=999") is True


def test_pdf_with_fragment_detected():
    assert _is_pdf_url("https://example.com/doc.pdf#page=2") is True


def test_uppercase_extension_detected():
    assert _is_pdf_url("https://example.com/REPORT.PDF") is True


def test_non_pdf_url_not_detected():
    assert _is_pdf_url("https://example.com/article.html") is False


def test_pdf_substring_in_query_not_detected():
    # 仅出现在查询参数中的 ".pdf" 不应触发 PDF 处理。
    assert _is_pdf_url("https://example.com/view?file=report.pdf") is False


def test_empty_url_not_detected():
    assert _is_pdf_url("") is False
