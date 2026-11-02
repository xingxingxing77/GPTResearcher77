"""GPT Researcher 的浏览器管理工序。

本模块提供 BrowserManager 类，负责网页抓取与从 URL 提取内容。
"""

from gpt_researcher.utils.workers import WorkerPool

from ..actions.utils import stream_output
from ..actions.web_scraping import scrape_urls
from ..scraper.utils import get_image_hash


class BrowserManager:
    """管理研究过程中的网页浏览与内容抓取。

    该类负责 URL 抓取、内容提取以及研究过程中的图片筛选。

    Attributes:
        researcher: 所属的 GPTResearcher 实例。
        worker_pool: 用于并行抓取的 worker 池。
    """

    def __init__(self, researcher):
        """初始化 BrowserManager。

        Args:
            researcher: 拥有该管理器的 GPTResearcher 实例。
        """
        self.researcher = researcher
        self.worker_pool = WorkerPool(
            researcher.cfg.max_scraper_workers,
            researcher.cfg.scraper_rate_limit_delay
        )

    async def browse_urls(self, urls: list[str]) -> list[dict]:
        """
        抓取一组 URL 的内容。

        Args:
            urls (list[str]): 待抓取的 URL 列表。

        Returns:
            list[dict]: 抓取内容结果列表。
        """
        if self.researcher.verbose:
            await stream_output(
                "logs",
                "scraping_urls",
                f"🌐 正在抓取 {len(urls)} 个 URL 的内容……",
                self.researcher.websocket,
            )

        scraped_content, images = await scrape_urls(
            urls, self.researcher.cfg, self.worker_pool
        )
        self.researcher.add_research_sources(scraped_content)
        new_images = self.select_top_images(images, k=4)  # 选出前 4 张图片
        self.researcher.add_research_images(new_images)

        if self.researcher.verbose:
            await stream_output(
                "logs",
                "scraping_content",
                f"📄 已抓取 {len(scraped_content)} 个页面的内容",
                self.researcher.websocket,
            )
            await stream_output(
                "logs",
                "scraping_images",
                f"🖼️ 从 {len(images)} 张图片中筛选出 {len(new_images)} 张新图片",
                self.researcher.websocket,
                True,
                new_images,
            )
            await stream_output(
                "logs",
                "scraping_complete",
                f"🌐 抓取完成",
                self.researcher.websocket,
            )

        return scraped_content

    def select_top_images(self, images: list[dict], k: int = 2) -> list[str]:
        """
        依据图片内容选出最相关的图片并去重。

        Args:
            images (list[dict]): 含 'url' 和 'score' 键的图片字典列表。
            k (int): 未找到高分图片时选取的图片数量。

        Returns:
            list[str]: 选中的图片 URL 列表。
        """
        unique_images = []
        seen_hashes = set()
        current_research_images = self.researcher.get_research_images()

        # 按分数从高到低处理图片
        for img in sorted(images, key=lambda im: im["score"], reverse=True):
            img_hash = get_image_hash(img['url'])
            if (
                img_hash
                and img_hash not in seen_hashes
                and img['url'] not in current_research_images
            ):
                seen_hashes.add(img_hash)
                unique_images.append(img["url"])

                if len(unique_images) == k:
                    break

        return unique_images
