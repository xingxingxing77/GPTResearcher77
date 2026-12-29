
from gpt_researcher.utils.workers import WorkerPool

from ..actions.web_scraping import scrape_urls
from ..events import get_event_bus_for
from ..scraper.utils import get_image_hash


class BrowserManager:

    def __init__(self, researcher):
        self.researcher = researcher
        self.worker_pool = WorkerPool(
            researcher.cfg.max_scraper_workers,
            researcher.cfg.scraper_rate_limit_delay
        )

    async def browse_urls(self, urls: list[str]) -> list[dict]:
        events = get_event_bus_for(self.researcher)
        events.progress("scraping_urls", f"🌐 正在抓取 {len(urls)} 个 URL 的内容……")

        scraped_content, images = await scrape_urls(
            urls, self.researcher.cfg, self.worker_pool
        )
        self.researcher.add_research_sources(scraped_content)
        new_images = self.select_top_images(images, k=4)
        self.researcher.add_research_images(new_images)

        events.progress(
            "scraping_content",
            f"📄 已抓取 {len(scraped_content)} 个页面的内容",
        )
        events.progress(
            "scraping_images",
            f"🖼️ 从 {len(images)} 张图片中筛选出 {len(new_images)} 张新图片",
            data=new_images,
        )
        events.progress("scraping_complete", "🌐 抓取完成")

        return scraped_content

    def select_top_images(self, images: list[dict], k: int = 2) -> list[str]:
        unique_images = []
        seen_hashes = set()
        current_research_images = self.researcher.get_research_images()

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
