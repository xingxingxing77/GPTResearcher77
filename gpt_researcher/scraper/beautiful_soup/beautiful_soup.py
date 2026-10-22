import logging
import time

from bs4 import BeautifulSoup

from ..utils import get_relevant_images, extract_title, get_text_from_soup, clean_soup

logger = logging.getLogger(__name__)

# 值得重试一次的响应码：限流与临时性服务器错误。
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
MAX_CONTENT_BYTES = 10 * 1024 * 1024  # 超过 10MB 的页面直接跳过


class BeautifulSoupScraper:

    def __init__(self, link, session=None):
        self.link = link
        self.session = session

    def scrape(self):
        """获取页面并提取清洗后的文本、图片和标题。

        Returns:
            (content, image_urls, title) 元组。页面无法获取或没有可用内容时
            返回空值。
        """
        response = self._fetch()
        if response is None:
            return "", [], ""

        try:
            # 若 Content-Type 头未声明 charset，response.encoding 默认是 ISO-8859-1，
            # 会把很多 UTF-8 页面解码成乱码。仅在服务端确实声明了 charset 时才采信，
            # 否则交由 BeautifulSoup 从文档自身推断编码。
            content_type = response.headers.get("Content-Type", "")
            declared_encoding = response.encoding if "charset" in content_type.lower() else None
            soup = BeautifulSoup(
                response.content, "lxml", from_encoding=declared_encoding
            )

            soup = clean_soup(soup)

            content = get_text_from_soup(soup)

            image_urls = get_relevant_images(soup, self.link)

            # 使用工具函数提取标题
            title = extract_title(soup)

            return content, image_urls, title

        except Exception as e:
            logger.error(f"解析 {self.link} 时出错：{e}")
            return "", [], ""

    def _fetch(self):
        """GET 请求页面，临时性失败时重试一次。

        成功时返回响应；页面不可达、返回错误状态或体积过大不值得解析时返回 None。
        """
        for attempt in (1, 2):
            try:
                response = self.session.get(self.link, timeout=10)
            except Exception as e:
                logger.warning(f"请求 {self.link} 失败（第 {attempt} 次尝试）：{e}")
                if attempt == 1:
                    time.sleep(1)
                    continue
                return None

            if response.status_code in RETRYABLE_STATUS_CODES and attempt == 1:
                logger.warning(
                    f"{self.link} 返回 HTTP {response.status_code}，重试一次"
                )
                time.sleep(1)
                continue

            if response.status_code >= 400:
                # 不要把错误/付费墙页面当成正文解析
                logger.warning(f"{self.link} 返回 HTTP {response.status_code}，已跳过")
                return None

            content_length = response.headers.get("Content-Length")
            if content_length and int(content_length) > MAX_CONTENT_BYTES:
                logger.warning(f"{self.link} 内容过大（{content_length} 字节），已跳过")
                return None

            return response

        return None
