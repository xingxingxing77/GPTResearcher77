from typing import Any
from colorama import Fore, Style

from gpt_researcher.utils.workers import WorkerPool
from ..events import EventKind, get_event_bus
from ..scraper import Scraper
from ..scraper.scraper import ScraperDependencyMissing
from ..config.config import Config
from ..utils.logger import get_formatted_logger

logger = get_formatted_logger()


async def scrape_urls(
    urls, cfg: Config, worker_pool: WorkerPool
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    抓取 URL 列表
    Args:
        urls: URL 列表
        cfg: 配置（可选）

    Returns:
        tuple[list[dict[str, Any]], list[dict[str, Any]]]: 包含抓取内容与图片的元组

    """
    scraped_data = []
    images = []
    user_agent = (
        cfg.user_agent
        if cfg
        else "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
    )

    scraper = None
    try:
        scraper = Scraper(urls, user_agent, cfg.scraper, worker_pool=worker_pool)
        scraped_data = await scraper.run()
        for item in scraped_data:
            if 'image_urls' in item:
                images.extend(item['image_urls'])
    except ScraperDependencyMissing as e:
        logger.error("scrape_urls 出错：%s", e)
        get_event_bus().emit(
            EventKind.WARNING,
            "scraper_dependency_missing",
            str(e),
        )
    except Exception as e:
        logger.error("scrape_urls 出错：%s", e)
    finally:
        # 关闭 requests.Session，释放其底层连接池（以及保持活连接的 socket）
        if scraper is not None and getattr(scraper, "session", None) is not None:
            scraper.session.close()

    return scraped_data, images


async def filter_urls(urls: list[str], config: Config) -> list[str]:
    """
    根据配置过滤 URL。

    Args:
        urls (list[str]): 待过滤的 URL 列表。
        config (Config): 配置对象。

    Returns:
        list[str]: 过滤后的 URL 列表。
    """
    filtered_urls = []
    for url in urls:
        # 在此实现过滤逻辑
        # 例如可以排除特定域名或 URL 模式
        if not any(excluded in url for excluded in config.excluded_domains):
            filtered_urls.append(url)
    return filtered_urls

async def extract_main_content(html_content: str) -> str:
    """
    从 HTML 中提取正文内容。

    Args:
        html_content (str): 原始 HTML 内容。

    Returns:
        str: 提取出的正文内容。
    """
    # 在此实现正文提取逻辑
    # 可以使用 BeautifulSoup 等库，或自定义解析逻辑
    # 目前仅原样返回 HTML 作为占位
    return html_content

async def process_scraped_data(scraped_data: list[dict[str, Any]], config: Config) -> list[dict[str, Any]]:
    """
    处理抓取到的数据，提取并清洗正文内容。

    Args:
        scraped_data (list[dict[str, Any]]): 包含抓取数据的字典列表。
        config (Config): 配置对象。

    Returns:
        list[dict[str, Any]]: 处理后的抓取数据。
    """
    processed_data = []
    for item in scraped_data:
        if item['status'] == 'success':
            main_content = await extract_main_content(item['content'])
            processed_data.append({
                'url': item['url'],
                'content': main_content,
                'status': 'success'
            })
        else:
            processed_data.append(item)
    return processed_data
