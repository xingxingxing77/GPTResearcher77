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
        try:
            api_key = os.environ["TAVILY_API_KEY"]
        except KeyError:
            raise Exception(
                "未找到 Tavily API key。请设置 TAVILY_API_KEY 环境变量。")
        return api_key

    def scrape(self) -> tuple:

        try:
            response = self.tavily_client.extract(urls=self.link)
            if response['failed_results']:
                return "", [], ""

            response_bs = self.session.get(self.link, timeout=4)
            soup = BeautifulSoup(
                response_bs.content, "lxml", from_encoding=response_bs.encoding
            )

            content = response['results'][0]['raw_content']

            image_urls = get_relevant_images(soup, self.link)

            title = extract_title(soup)

            return content, image_urls, title

        except Exception as e:
            print("错误！：" + str(e))
            return "", [], ""