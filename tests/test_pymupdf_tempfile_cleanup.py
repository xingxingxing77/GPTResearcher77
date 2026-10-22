"""回归测试：PyMuPDFScraper 不得泄漏下载的临时文件。

抓取远程 PDF 时，抓取器会先下载到
``NamedTemporaryFile(delete=False, suffix=".pdf")``，再用
``PyMuPDFLoader`` 加载。旧代码只在成功路径上调用 ``os.remove(temp_filename)``，
因此解析失败（PDF 损坏/不完整时 ``PyMuPDFLoader.load`` 抛异常）
每次都会在磁盘上留下临时文件。该异常随后又被宽泛的 ``except`` 吞掉，
所以这种泄漏是静默的。
"""

import os
import glob
import tempfile
from unittest.mock import MagicMock, patch

from gpt_researcher.scraper.pymupdf.pymupdf import PyMuPDFScraper


class _FakeResponse:
    def raise_for_status(self):
        return None

    def iter_content(self, chunk_size=8192):
        yield b"%PDF-1.4 not-a-real-pdf"


def _temp_pdfs() -> set:
    return set(glob.glob(os.path.join(tempfile.gettempdir(), "*.pdf")))


def test_tempfile_removed_when_loader_raises():
    scraper = PyMuPDFScraper("https://example.com/broken.pdf")

    before = _temp_pdfs()

    with patch(
        "gpt_researcher.scraper.pymupdf.pymupdf.requests.get",
        return_value=_FakeResponse(),
    ), patch(
        "gpt_researcher.scraper.pymupdf.pymupdf.PyMuPDFLoader"
    ) as mock_loader:
        mock_loader.return_value.load.side_effect = RuntimeError("corrupt PDF")

        content, images, title = scraper.scrape()

    # 宽泛的 except 仍然返回空结果契约……
    assert (content, images, title) == ("", [], "")
    # ……但不会留下新的 *.pdf 临时文件。
    leaked = _temp_pdfs() - before
    assert not leaked, f"PyMuPDFScraper leaked temp file(s): {leaked}"
