from bs4 import BeautifulSoup
import os
from ..utils import get_relevant_images

class FireCrawl:

    def __init__(self, link, session=None):
        self.link = link
        self.session = session
        from firecrawl import FirecrawlApp
        self.firecrawl = FirecrawlApp(api_key=self.get_api_key(), api_url=self.get_server_url())

    def get_api_key(self) -> str:
        """
        获取 FireCrawl 的 API key
        Returns:
        Api key (str)
        """
        try:
            api_key = os.environ["FIRECRAWL_API_KEY"]
        except KeyError:
            raise Exception(
                "未找到 FireCrawl API key。请设置 FIRECRAWL_API_KEY 环境变量。")
        return api_key

    def get_server_url(self) -> str:
        """
        获取 FireCrawl 服务器 URL。
        默认为官方 FireCrawl 服务器（'https://api.firecrawl.dev'）。
        Returns:
        server url (str)
        """
        try:
            server_url = os.environ["FIRECRAWL_SERVER_URL"]
        except KeyError:
            server_url = 'https://api.firecrawl.dev'
        return server_url

    def scrape(self) -> tuple:
        """
        该函数使用 FireCrawl Python SDK 从指定链接提取内容和标题，
        链接中的图片则使用 `gpt_researcher/scraper/utils.py` 中的函数提取。

        Returns:
          `scrape` 方法返回一个元组，包含提取到的内容、图片 URL 列表，
        以及 `self.link` 指向网页的标题。它使用 FireCrawl Python SDK
        提取并清洗网页内容。若过程中出现异常，则打印错误信息并返回空结果。
        """

        try:
            # 已修复：将 scrape_url() 改为 scrape()，以匹配 FireCrawl SDK v4.6.0+
            response = self.firecrawl.scrape(url=self.link, formats=["markdown"])

            # 检查页面是否抓取成功
            # 已修复：直接访问 metadata 属性（而不是按字典键访问）
            if response.metadata and response.metadata.error:
                print("抓取失败！：" + str(response.metadata.error))
                return "", [], ""
            elif response.metadata and response.metadata.status_code and response.metadata.status_code != 200:
                print(f"抓取失败！状态码：{response.metadata.status_code}")
                return "", [], ""

            # 从 FireCrawl 响应中提取内容（markdown）和标题
            # 已修复：直接访问属性（而不是按字典键访问）
            content = response.markdown if response.markdown else ""
            title = response.metadata.title if response.metadata and response.metadata.title else ""

            # 解析响应 HTML，构造 BeautifulSoup 对象供工具函数使用
            response_bs = self.session.get(self.link, timeout=4)
            soup = BeautifulSoup(
                response_bs.content, "lxml", from_encoding=response_bs.encoding
            )

            # 使用工具函数获取相关图片
            image_urls = get_relevant_images(soup, self.link)

            return content, image_urls, title

        except Exception as e:
            print("错误！：" + str(e))
            return "", [], ""
