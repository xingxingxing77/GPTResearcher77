from __future__ import annotations

import traceback
import pickle
from pathlib import Path
from sys import platform
import time
import random
import string
import os

from bs4 import BeautifulSoup
from typing import Iterable, cast

from .processing.scrape_skills import (scrape_pdf_with_pymupdf,
                                       scrape_pdf_with_arxiv)

from urllib.parse import urljoin, urlparse


def _is_pdf_url(url: str) -> bool:
    """当 ``url`` 指向 PDF 时返回 True。

    只检查路径部分，避免查询串/锚点掩盖扩展名（形如
    ``https://host/doc.pdf?sig=...`` 的签名 CDN/S3 链接非常常见），
    并采用不区分大小写的判断，因为 ``.PDF`` 同样是合法后缀。
    """
    if not url:
        return False
    return urlparse(url).path.lower().endswith(".pdf")

from ..utils import get_relevant_images, extract_title, get_text_from_soup, clean_soup

FILE_DIR = Path(__file__).parent.parent

class BrowserScraper:
    def __init__(self, url: str, session=None):
        self.url = url
        self.session = session
        self.selenium_web_browser = "chrome"
        self.headless = False
        self.user_agent = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                           "AppleWebKit/537.36 (KHTML, like Gecko) "
                           "Chrome/128.0.0.0 Safari/537.36")
        self.driver = None
        self.use_browser_cookies = False
        self._import_selenium()  # 仅在用到时导入，避免不必要的依赖
        self.cookie_filename = f"{self._generate_random_string(8)}.pkl"

    def scrape(self) -> tuple:
        if not self.url:
            print("未指定 URL")
            return "", [], ""

        try:
            self.setup_driver()
            self._visit_google_and_save_cookies()
            self._load_saved_cookies()
            self._add_header()

            text, image_urls, title = self.scrape_text_with_selenium()
            return text, image_urls, title
        except Exception as e:
            print(f"抓取过程中出错：{str(e)}")
            print("完整堆栈：")
            print(traceback.format_exc())
            # 返回空内容，使失败被丢弃，而不是把错误文本当成页面正文传给下游。
            return "", [], ""
        finally:
            if self.driver:
                self.driver.quit()
            self._cleanup_cookie_file()

    def _import_selenium(self):
        try:
            global webdriver, By, EC, WebDriverWait, TimeoutException, WebDriverException
            from selenium import webdriver
            from selenium.webdriver.common.by import By
            from selenium.webdriver.support import expected_conditions as EC
            from selenium.webdriver.support.wait import WebDriverWait
            from selenium.common.exceptions import TimeoutException, WebDriverException

            global ChromeOptions, FirefoxOptions, SafariOptions
            from selenium.webdriver.chrome.options import Options as ChromeOptions
            from selenium.webdriver.firefox.options import Options as FirefoxOptions
            from selenium.webdriver.safari.options import Options as SafariOptions
        except ImportError as e:
            print(f"导入 Selenium 失败：{str(e)}")
            print("请安装 Selenium 及其依赖后再使用 BrowserScraper。")
            print("可使用 pip 安装 Selenium：")
            print("    请安装 selenium：pip install selenium")
            print("如果使用虚拟环境，请确认已激活。")
            raise ImportError(
                "需要 Selenium 但尚未安装。安装说明见上方错误信息。") from e

    def setup_driver(self) -> None:
        # print(f"正在初始化 {self.selenium_web_browser} 驱动……")

        options_available = {
            "chrome": ChromeOptions,
            "firefox": FirefoxOptions,
            "safari": SafariOptions,
        }

        options = options_available[self.selenium_web_browser]()
        options.add_argument(f"user-agent={self.user_agent}")
        if self.headless:
            options.add_argument("--headless")
        options.add_argument("--enable-javascript")

        try:
            if self.selenium_web_browser == "firefox":
                self.driver = webdriver.Firefox(options=options)
            elif self.selenium_web_browser == "safari":
                self.driver = webdriver.Safari(options=options)
            else:  # chrome
                if platform == "linux" or platform == "linux2":
                    options.add_argument("--disable-dev-shm-usage")
                    options.add_argument("--remote-debugging-port=9222")
                options.add_argument("--no-sandbox")
                options.add_experimental_option("prefs", {"download_restrictions": 3})
                self.driver = webdriver.Chrome(options=options)

            if self.use_browser_cookies:
                self._load_browser_cookies()

            # print(f"{self.selenium_web_browser.capitalize()} 驱动初始化成功。")
        except Exception as e:
            print(f"初始化 {self.selenium_web_browser} 驱动失败：{str(e)}")
            print("完整堆栈：")
            print(traceback.format_exc())
            raise

    def _load_saved_cookies(self):
        """在访问目标 URL 前加载已保存的 cookie"""
        cookie_file = Path(self.cookie_filename)
        if cookie_file.exists():
            cookies = pickle.load(open(self.cookie_filename, "rb"))
            for cookie in cookies:
                self.driver.add_cookie(cookie)
        else:
            print("未找到已保存的 cookie。")

    def _load_browser_cookies(self):
        """直接从浏览器加载 cookie"""
        try:
            import browser_cookie3
        except ImportError:
            print(
                "未安装 browser_cookie3。请使用以下命令安装：pip install browser_cookie3"
            )
            return

        if self.selenium_web_browser == "chrome":
            cookies = browser_cookie3.chrome()
        elif self.selenium_web_browser == "firefox":
            cookies = browser_cookie3.firefox()
        else:
            print(f"{self.selenium_web_browser} 不支持加载 cookie")
            return

        for cookie in cookies:
            self.driver.add_cookie({'name': cookie.name, 'value': cookie.value, 'domain': cookie.domain})

    def _cleanup_cookie_file(self):
        """删除 cookie 文件"""
        cookie_file = Path(self.cookie_filename)
        if cookie_file.exists():
            try:
                os.remove(self.cookie_filename)
            except Exception as e:
                print(f"删除 cookie 文件失败：{str(e)}")
        else:
            print("没有可删除的 cookie 文件。")

    def _generate_random_string(self, length):
        """生成指定长度的随机字符串"""
        return "".join(random.choices(string.ascii_letters + string.digits, k=length))

    def _get_domain(self):
        """从 URL 中提取域名"""
        from urllib.parse import urlparse

        """从 URL 获取域名，并去除开头的 'www'"""
        domain = urlparse(self.url).netloc
        return domain[4:] if domain.startswith("www.") else domain

    def _visit_google_and_save_cookies(self):
        """在访问目标 URL 前先访问 Google 并保存 cookie"""
        try:
            self.driver.get("https://www.google.com")
            time.sleep(2)  # 等待 cookie 写入

            # 将 cookie 保存到文件
            cookies = self.driver.get_cookies()
            pickle.dump(cookies, open(self.cookie_filename, "wb"))

            # print("Google cookie 保存成功。")
        except Exception as e:
            print(f"访问 Google 并保存 cookie 失败：{str(e)}")
            print("完整堆栈：")
            print(traceback.format_exc())

    def scrape_text_with_selenium(self) -> tuple:
        self.driver.get(self.url)

        try:
            WebDriverWait(self.driver, 20).until(
                EC.presence_of_element_located((By.TAG_NAME, "body"))
            )
        except TimeoutException as e:
            print("等待页面加载超时")
            print(f"完整堆栈：\n{traceback.format_exc()}")
            return "页面加载超时", [], ""

        self._scroll_to_bottom()

        if _is_pdf_url(self.url):
            text = scrape_pdf_with_pymupdf(self.url)
            return text, [], ""
        elif "arxiv" in self.url:
            doc_num = self.url.split("/")[-1]
            text = scrape_pdf_with_arxiv(doc_num)
            return text, [], ""
        else:
            page_source = self.driver.execute_script(
                "return document.documentElement.outerHTML;"
            )
            soup = BeautifulSoup(page_source, "lxml")

            soup = clean_soup(soup)

            text = get_text_from_soup(soup)
            image_urls = get_relevant_images(soup, self.url)
            title = extract_title(soup)

        return text, image_urls, title

    def _scroll_to_bottom(self):
        """滚动到页面底部以加载全部内容"""
        last_height = self.driver.execute_script("return document.body.scrollHeight")
        while True:
            self.driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(2)  # 等待内容加载
            new_height = self.driver.execute_script("return document.body.scrollHeight")
            if new_height == last_height:
                break
            last_height = new_height

    def _scroll_to_percentage(self, ratio: float) -> None:
        """滚动到页面的指定百分比位置"""
        if ratio < 0 or ratio > 1:
            raise ValueError("百分比应在 0 到 1 之间")
        self.driver.execute_script(f"window.scrollTo(0, document.body.scrollHeight * {ratio});")

    def _add_header(self) -> None:
        """向网页注入一个悬浮层"""
        self.driver.execute_script(open(f"{FILE_DIR}/browser/js/overlay.js", "r").read())
