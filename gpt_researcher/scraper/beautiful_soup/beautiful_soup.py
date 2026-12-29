import logging
import time

from bs4 import BeautifulSoup

from ..utils import get_relevant_images, extract_title, get_text_from_soup, clean_soup

logger = logging.getLogger(__name__)

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
MAX_CONTENT_BYTES = 10 * 1024 * 1024


class BeautifulSoupScraper:

    def __init__(self, link, session=None):
        self.link = link
        self.session = session

    def scrape(self):
        response = self._fetch()
        if response is None:
            return "", [], ""

        try:
            content_type = response.headers.get("Content-Type", "")
            declared_encoding = response.encoding if "charset" in content_type.lower() else None
            soup = BeautifulSoup(
                response.content, "lxml", from_encoding=declared_encoding
            )

            soup = clean_soup(soup)

            content = get_text_from_soup(soup)

            image_urls = get_relevant_images(soup, self.link)

            title = extract_title(soup)

            return content, image_urls, title

        except Exception as e:
            logger.error(f"解析 {self.link} 时出错：{e}")
            return "", [], ""

    def _fetch(self):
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
                logger.warning(f"{self.link} 返回 HTTP {response.status_code}，已跳过")
                return None

            content_length = response.headers.get("Content-Length")
            if content_length and int(content_length) > MAX_CONTENT_BYTES:
                logger.warning(f"{self.link} 内容过大（{content_length} 字节），已跳过")
                return None

            return response

        return None
