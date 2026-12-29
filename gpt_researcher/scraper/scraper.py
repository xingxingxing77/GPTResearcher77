
import asyncio
import importlib
import logging
import os
import subprocess
import sys
from urllib.parse import urlparse

import requests
from colorama import Fore, init

from gpt_researcher.utils.workers import WorkerPool

from . import (
    ArxivScraper,
    BeautifulSoupScraper,
    BrowserScraper,
    FireCrawl,
    NoDriverScraper,
    PyMuPDFScraper,
    TavilyExtract,
    WebBaseLoaderScraper,
)


def _auto_install_enabled() -> bool:
    value = str(os.environ.get("SCRAPER_AUTO_INSTALL", "false")).strip().lower()
    return value in ("1", "true", "yes", "on")


class ScraperDependencyMissing(ImportError):

    def __init__(self, scraper_name: str, pip_name: str, import_name: str):
        self.scraper_name = scraper_name
        self.pip_name = pip_name
        self.import_name = import_name
        super().__init__(
            f"抓取器 {scraper_name} 缺少依赖包 {pip_name}（导入名 {import_name}）。"
            f"请执行 `pip install -U {pip_name}`，或设置 SCRAPER_AUTO_INSTALL=true 恢复自动安装。"
        )


class Scraper:

    def __init__(self, urls, user_agent, scraper, worker_pool: WorkerPool):
        unique_urls = list(dict.fromkeys(urls))
        duplicates_removed = len(urls) - len(unique_urls)

        self.urls = unique_urls
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": user_agent})
        self.scraper = scraper
        if self.scraper == "tavily_extract":
            self._check_pkg(self.scraper)
        if self.scraper == "firecrawl":
            self._check_pkg(self.scraper)
        self.logger = logging.getLogger(__name__)
        self.worker_pool = worker_pool

        if duplicates_removed > 0:
            self.logger.info(
                f"已移除 {duplicates_removed} 个重复 URL。"
                f"实际抓取 {len(unique_urls)} 个唯一 URL（原为 {len(urls)} 个）。"
            )

    async def run(self):
        contents = await asyncio.gather(
            *(self.extract_data_from_url(url, self.session) for url in self.urls)
        )

        res = [content for content in contents if content["raw_content"] is not None]
        return res

    def _check_pkg(self, scrapper_name: str) -> None:
        pkg_map = {
            "tavily_extract": {
                "package_installation_name": "tavily-python",
                "import_name": "tavily",
            },
            "firecrawl": {
                "package_installation_name": "firecrawl-py",
                "import_name": "firecrawl",
            },
        }
        pkg = pkg_map[scrapper_name]
        if not importlib.util.find_spec(pkg["import_name"]):
            pkg_inst_name = pkg["package_installation_name"]
            if not _auto_install_enabled():
                raise ScraperDependencyMissing(
                    scrapper_name, pkg_inst_name, pkg["import_name"]
                )
            init(autoreset=True)
            print(Fore.YELLOW + f"未找到 {pkg_inst_name}，正在尝试安装……")
            try:
                subprocess.check_call(
                    [sys.executable, "-m", "pip", "install", pkg_inst_name]
                )
                importlib.invalidate_caches()
                print(Fore.GREEN + f"{pkg_inst_name} 安装成功。")
            except subprocess.CalledProcessError:
                raise ImportError(
                    Fore.RED
                    + f"无法安装 {pkg_inst_name}。请手动执行 "
                    f"`pip install -U {pkg_inst_name}`"
                )

    async def extract_data_from_url(self, link, session):
        async with self.worker_pool.throttle():
            try:
                Scraper = self.get_scraper(link)
                scraper = Scraper(link, session)

                scraper_name = scraper.__class__.__name__
                self.logger.info(f"\n=== Using {scraper_name} ===")

                if hasattr(scraper, "scrape_async"):
                    content, image_urls, title = await scraper.scrape_async()
                else:
                    (
                        content,
                        image_urls,
                        title,
                    ) = await asyncio.get_running_loop().run_in_executor(
                        self.worker_pool.executor, scraper.scrape
                    )

                if len(content) < 100:
                    self.logger.warning(f"{link} 的内容过短或为空")
                    return {
                        "url": link,
                        "raw_content": None,
                        "image_urls": [],
                        "title": title,
                    }

                self.logger.info(f"\n标题：{title}")
                self.logger.info(
                    f"内容长度：{len(content) if content else 0} 字符"
                )
                self.logger.info(f"图片数量：{len(image_urls)}")
                self.logger.info(f"URL：{link}")
                self.logger.info("=" * 50)

                if not content or len(content) < 100:
                    self.logger.warning(f"{link} 的内容过短或为空")
                    return {
                        "url": link,
                        "raw_content": None,
                        "image_urls": [],
                        "title": title,
                    }

                return {
                    "url": link,
                    "raw_content": content,
                    "image_urls": image_urls,
                    "title": title,
                }

            except Exception as e:
                self.logger.error(f"处理 {link} 时出错：{str(e)}")
                return {"url": link, "raw_content": None, "image_urls": [], "title": ""}

    def get_scraper(self, link):

        SCRAPER_CLASSES = {
            "pdf": PyMuPDFScraper,
            "arxiv": ArxivScraper,
            "bs": BeautifulSoupScraper,
            "web_base_loader": WebBaseLoaderScraper,
            "browser": BrowserScraper,
            "nodriver": NoDriverScraper,
            "tavily_extract": TavilyExtract,
            "firecrawl": FireCrawl,
        }

        scraper_key = None

        path = urlparse(link).path
        if path.lower().endswith(".pdf"):
            scraper_key = "pdf"
        elif "arxiv.org" in link:
            scraper_key = "arxiv"
        else:
            scraper_key = self.scraper

        scraper_class = SCRAPER_CLASSES.get(scraper_key)
        if scraper_class is None:
            raise Exception("未找到抓取器。")

        return scraper_class
