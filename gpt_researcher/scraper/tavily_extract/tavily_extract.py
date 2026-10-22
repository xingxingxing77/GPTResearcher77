from bs4 import BeautifulSoup
import os
from ..utils import get_relevant_images, extract_title

class TavilyExtract:

    def __init__(self, link, session=None):
        self.link = link
        self.session = session
        from tavily import TavilyClient
        self.tavily_client = TavilyClient(api_key=self.get_api_key())

    def get_api_key(self) -> str:
        """
        获取 Tavily 的 API key
        Returns:
        Api key (str)
        """
        try:
            api_key = os.environ["TAVILY_API_KEY"]
        except KeyError:
            raise Exception(
                "未找到 Tavily API key。请设置 TAVILY_API_KEY 环境变量。")
        return api_key

    def scrape(self) -> tuple:
        """
        该函数使用 Tavily Python SDK 从指定链接提取内容，
        链接中的标题和图片则使用 `gpt_researcher/scraper/utils.py` 中的函数提取。

        Returns:
          `scrape` 方法返回一个元组，包含提取到的内容、图片 URL 列表，
        以及 `self.link` 指向网页的标题。它使用 Tavily Python SDK
        提取并清洗网页内容。若过程中出现异常，则打印错误信息并返回空结果。
        """

        try:
            response = self.tavily_client.extract(urls=self.link)
            if response['failed_results']:
                return "", [], ""

            # 解析响应 HTML，构造 BeautifulSoup 对象供工具函数使用
            response_bs = self.session.get(self.link, timeout=4)
            soup = BeautifulSoup(
                response_bs.content, "lxml", from_encoding=response_bs.encoding
            )

            # 传给 tavily_client 的只有一个链接，因此结果中只有一条记录。
            content = response['results'][0]['raw_content']

            # 使用工具函数获取相关图片
            image_urls = get_relevant_images(soup, self.link)

            # 使用工具函数提取标题
            title = extract_title(soup)

            return content, image_urls, title

        except Exception as e:
            print("错误！：" + str(e))
            return "", [], ""