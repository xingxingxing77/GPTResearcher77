"""GPT Researcher 的检索器工厂与工具。

本模块提供用于实例化和管理各类搜索检索器实现的函数。
"""


def get_retriever(retriever: str):
    """按名称获取检索器类。

    Args:
        retriever: 要获取的检索器名称（如 'google'、'tavily'、'duckduckgo'）。

    Returns:
        找到时返回检索器类，否则返回 None。

    Supported retrievers:
        - google: Google 自定义搜索
        - searx: SearX 搜索引擎
        - searchapi: SearchAPI 服务
        - serpapi: SerpAPI 服务
        - serper: Serper API
        - duckduckgo: DuckDuckGo 搜索
        - bing: Bing 搜索
        - brave: Brave Search API
        - arxiv: arXiv 学术搜索
        - tavily: Tavily 搜索 API
        - exa: Exa 搜索
        - crw: fastCRW 搜索（兼容 Firecrawl 的网页抓取器）
        - semantic_scholar: Semantic Scholar 学术搜索
        - pubmed_central: PubMed Central 医学文献
        - openalex: OpenAlex 学术作品目录
        - custom: 用户自定义检索器
        - mcp: Model Context Protocol 检索器
        - xquik: Xquik X/Twitter 搜索
        - getxapi: GetXAPI X/Twitter 搜索
    """
    from ..tools.registry import retriever_class

    return retriever_class(retriever)


def get_retrievers(headers: dict[str, str], cfg):
    """
    根据 headers、配置或默认值确定要使用的检索器。

    Args:
        headers (dict): 请求头字典
        cfg: 配置对象

    Returns:
        list: 用于搜索的检索器类列表。
    """
    # 先检查 headers 中是否指定了多个检索器
    if headers.get("retrievers"):
        retrievers = headers.get("retrievers").split(",")
    # 若没有，再检查 headers 中的单个检索器
    elif headers.get("retriever"):
        retrievers = [headers.get("retriever")]
    # 若 headers 中也没有，检查配置中的多个检索器
    elif cfg.retrievers:
        # 兼容配置中列表和字符串两种写法
        if isinstance(cfg.retrievers, str):
            retrievers = cfg.retrievers.split(",")
        else:
            retrievers = cfg.retrievers
    # 若仍未找到，检查配置中的单个检索器
    elif cfg.retriever:
        retrievers = [cfg.retriever]
    # 若仍未设置，使用默认检索器
    else:
        retrievers = [get_default_retriever().__name__]

    # 去掉每个检索器名称的空格，使带空格的逗号分隔列表
    # （如来自请求头或配置的 "tavily, exa"）能正确解析，
    # 而不是静默回退到默认检索器。
    retrievers = [r.strip() for r in retrievers if r and r.strip()]

    # 将检索器名称转换为对应的检索器类
    # 对任何无效的检索器名称，回退到 get_default_retriever()
    retriever_classes = [get_retriever(r) or get_default_retriever() for r in retrievers]
    
    return retriever_classes


def get_default_retriever():
    """获取默认检索器类。

    Returns:
        作为默认搜索提供商的 TavilySearch 检索器类。
    """
    from ..tools.registry import retriever_class

    return retriever_class("tavily")