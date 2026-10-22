"""Scraper.get_scraper 中 PDF 识别的回归测试。

过去用 ``link.endswith(".pdf")`` 识别 PDF 链接，它：
  * 会漏掉带查询串/锚点的链接（形如
    ``https://host/doc.pdf?sig=...`` 的签名 CDN/S3 链接非常常见），且
  * 区分大小写，因此 ``.PDF`` 无法被识别。

这两种情况下，真实 PDF 会被路由到配置的 HTML 抓取器
（如 BeautifulSoup）而不是 PyMuPDFScraper，产生垃圾或空内容。
这些测试锁定正确的路由。
"""

import unittest

from gpt_researcher.scraper.scraper import Scraper
from gpt_researcher.scraper import PyMuPDFScraper, BeautifulSoupScraper


def _scraper():
    # get_scraper 不使用 worker_pool；默认抓取器为 "bs"。
    return Scraper(urls=["https://example.com"], user_agent="ua", scraper="bs", worker_pool=None)


class GetScraperPdfDetectionTests(unittest.TestCase):
    def test_plain_pdf_url_uses_pymupdf(self):
        s = _scraper()
        self.assertIs(s.get_scraper("https://example.com/doc.pdf"), PyMuPDFScraper)

    def test_pdf_with_query_string_uses_pymupdf(self):
        s = _scraper()
        self.assertIs(
            s.get_scraper("https://example.com/doc.pdf?sig=abc123&exp=999"),
            PyMuPDFScraper,
        )

    def test_pdf_with_fragment_uses_pymupdf(self):
        s = _scraper()
        self.assertIs(s.get_scraper("https://example.com/doc.pdf#page=2"), PyMuPDFScraper)

    def test_uppercase_pdf_extension_uses_pymupdf(self):
        s = _scraper()
        self.assertIs(s.get_scraper("https://example.com/REPORT.PDF"), PyMuPDFScraper)

    def test_non_pdf_url_uses_default_scraper(self):
        s = _scraper()
        self.assertIs(s.get_scraper("https://example.com/article"), BeautifulSoupScraper)

    def test_pdf_substring_in_query_is_not_treated_as_pdf(self):
        # 只有查询参数中含 "pdf"，路径扩展名并非 pdf -> 不应识别为 PDF。
        s = _scraper()
        self.assertIs(
            s.get_scraper("https://example.com/article?format=pdf"),
            BeautifulSoupScraper,
        )


if __name__ == "__main__":
    unittest.main()
