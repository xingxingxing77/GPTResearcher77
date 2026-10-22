from bs4 import BeautifulSoup
from urllib.parse import urljoin
import requests
from ..utils import get_relevant_images, extract_title

class WebBaseLoaderScraper:

    def __init__(self, link, session=None):
        self.link = link
        self.session = session or requests.Session()

    def scrape(self) -> tuple:
        """
        使用 WebBaseLoader 对象抓取网页内容，并返回拼接后的页面内容。

        Returns:
          `scrape` 方法返回名为 `content` 的字符串，即 `WebBaseLoader` 加载到的页面内容拼接结果。
        若过程中出现异常，则打印错误信息并返回空字符串。
        """
        try:
            from langchain_community.document_loaders import WebBaseLoader
            loader = WebBaseLoader(self.link)
            loader.requests_kwargs = {"verify": False}
            docs = loader.load()
            content = ""

            for doc in docs:
                content += doc.page_content

            response = self.session.get(self.link)
            soup = BeautifulSoup(response.content, 'html.parser')
            image_urls = get_relevant_images(soup, self.link)
            
            # 使用工具函数提取标题
            title = extract_title(soup)

            return content, image_urls, title

        except Exception as e:
            print("错误！：" + str(e))
            return "", [], ""
