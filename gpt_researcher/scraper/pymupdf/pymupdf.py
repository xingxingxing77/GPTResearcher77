import os
import requests
import tempfile
from urllib.parse import urlparse
from langchain_community.document_loaders import PyMuPDFLoader


class PyMuPDFScraper:

    def __init__(self, link, session=None):
        """
        使用链接和可选的 session 初始化抓取器。

        Args:
          link (str): PDF 文档的 URL 或本地文件路径。
          session (requests.Session, optional): 可选的 HTTP 请求会话。
        """
        self.link = link
        self.session = session

    def is_url(self) -> bool:
        """
        检查 `link` 是否为合法 URL。

        Returns:
          bool: 若链接是合法 URL 则为 True，否则为 False。
        """
        try:
            result = urlparse(self.link)
            return all([result.scheme, result.netloc])  # 检查合法的 scheme 与网络位置
        except Exception:
            return False

    def scrape(self) -> tuple[str, list[str], str]:
        """
        `scrape` 函数使用 PyMuPDFLoader 从链接（URL 或本地文件）加载文档，
        并以字符串形式返回文档内容。

        Returns:
          str: 加载到的文档的字符串表示。
        """
        try:
            if self.is_url():
                try:
                    response = requests.get(self.link, timeout=(5, 30), stream=True)
                    response.raise_for_status()
                except requests.exceptions.SSLError:
                    import logging
                    logging.getLogger(__name__).warning(
                        f"{self.link} 的 SSL 校验失败，改为不校验证书重试"
                    )
                    response = requests.get(self.link, timeout=(5, 30), stream=True, verify=False)
                    response.raise_for_status()

                with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as temp_file:
                    temp_filename = temp_file.name  # 获取临时文件名
                    for chunk in response.iter_content(chunk_size=8192):
                        temp_file.write(chunk)  # 将下载内容写入临时文件

                # 无论加载是否成功，都要清理下载的临时文件
                # （PyMuPDFLoader.load() 在 PDF 损坏或不完整时会抛异常）。
                try:
                    loader = PyMuPDFLoader(temp_filename)
                    doc = loader.load()
                finally:
                    try:
                        os.remove(temp_filename)
                    except OSError:
                        pass
            else:
                loader = PyMuPDFLoader(self.link)
                doc = loader.load()

            # 从文档中提取内容、图片（若有）和标题。
            image = []
            # 从所有页面提取内容，确保带封面的 PDF 也能通过校验。
            content = "\n".join(page.page_content for page in doc)
            title = doc[0].metadata.get("title", "") if doc else ""
            return content, image, title

        except requests.exceptions.Timeout:
            print(f"下载超时。请检查链接：{self.link}")
            return "", [], ""
        except Exception as e:
            print(f"加载 PDF 出错：{self.link} {e}")
            return "", [], ""
