# Google Serper 检索器

# 依赖库
import os
import requests
import json
import logging

import requests

from ...tools.adapters.search import ErrorSignalMixin, RetrieverNotConfigured

logger = logging.getLogger(__name__)


class SerperSearch(ErrorSignalMixin):
    """
    Google Serper 检索器，支持国家、语言和日期过滤
    """
    def __init__(self, query, query_domains=None, country=None, language=None, time_range=None, exclude_sites=None):
        """
        初始化 SerperSearch 对象
        Args:
            query (str): 搜索查询字符串。
            query_domains (list, optional): 搜索限定的域名列表，默认为 None。
            country (str, optional): 搜索结果的国家代码（如 'us'、'kr'、'jp'），默认为 None。
            language (str, optional): 搜索结果的语言代码（如 'en'、'ko'、'ja'），默认为 None。
            time_range (str, optional): 时间范围过滤（如 'qdr:h'、'qdr:d'、'qdr:w'、'qdr:m'、'qdr:y'），默认为 None。
            exclude_sites (list, optional): 需要从搜索结果中排除的站点列表，默认为 None。
        """
        self.query = query
        self.query_domains = query_domains or None
        self.country = country or os.getenv("SERPER_REGION")
        self.language = language or os.getenv("SERPER_LANGUAGE")
        self.time_range = time_range or os.getenv("SERPER_TIME_RANGE")
        self.exclude_sites = exclude_sites or self._get_exclude_sites_from_env()
        self.api_key = self.get_api_key()
        self._reset_outcome()

    def _get_exclude_sites_from_env(self):
        """
        从环境变量中获取需要排除的站点列表
        Returns:
            list: 需排除的站点列表
        """
        exclude_sites_env = os.getenv("SERPER_EXCLUDE_SITES", "")
        if exclude_sites_env:
            # 按逗号切分并去掉空格
            return [site.strip() for site in exclude_sites_env.split(",") if site.strip()]
        return []

    def get_api_key(self):
        """
        获取 Serper 的 API key
        Returns:

        """
        api_key = os.environ.get("SERPER_API_KEY")
        if not api_key:
            raise RetrieverNotConfigured("serper", "SERPER_API_KEY")
        return api_key

    def search(self, max_results=7):
        """
        搜索查询，可选国家、语言和时间过滤
        Returns:
            list: 含 title、href 和 body 的搜索结果列表
        """
        self._reset_outcome()
        print("正在用查询 {0} 搜索……".format(self.query))
        """适用于使用 Serper API 的通用互联网搜索查询。"""

        # 搜索查询（格式见 https://serper.dev/playground）
        url = "https://google.serper.dev/search"

        headers = {
            'X-API-KEY': self.api_key,
            'Content-Type': 'application/json'
        }

        # 构建搜索参数
        query_with_filters = self.query

        # 使用 Google 搜索语法排除站点
        if self.exclude_sites:
            for site in self.exclude_sites:
                query_with_filters += f" -site:{site}"

        # 若指定了域名则追加过滤条件
        if self.query_domains:
            # 在搜索查询中追加 site:domain1 OR site:domain2 OR ...
            domain_query = " site:" + " OR site:".join(self.query_domains)
            query_with_filters += domain_query

        search_params = {
            "q": query_with_filters,
            "num": max_results
        }

        # 存在时再追加可选参数
        if self.country:
            search_params["gl"] = self.country  # 地理位置（国家）

        if self.language:
            search_params["hl"] = self.language  # 界面语言

        if self.time_range:
            search_params["tbs"] = self.time_range  # 按时间搜索

        data = json.dumps(search_params)

        try:
            resp = requests.request("POST", url, timeout=10, headers=headers, data=data)
        except Exception as e:
            logger.warning(f"执行 Serper 搜索时出错：{e}")
            return self._fail(e)

        # 预处理结果。始终返回列表，使调用方（会执行
        # `len(...)` 或迭代）不会拿到 None。
        if resp is None:
            return self._fail("Serper 未返回响应")
        status = getattr(resp, "status_code", None)
        if isinstance(status, int) and not (200 <= status < 300):
            error = requests.HTTPError(f"HTTP {status}")
            error.response = resp
            return self._fail(error)
        try:
            search_results = json.loads(resp.text)
        except Exception as e:
            logger.warning(f"解析 Serper 响应出错：{e}")
            return self._fail(e)
        if search_results is None:
            return self._empty()

        results = search_results.get("organic") or [] if isinstance(search_results, dict) else []
        if not isinstance(results, list) or not results:
            return self._empty()
        search_results = []

        # 将结果归一化为与其他搜索 API 一致的格式
        # 被排除的站点已由查询参数过滤掉
        for result in results:
            if not isinstance(result, dict):
                continue
            href = result.get("link") or result.get("url") or ""
            if not href:
                continue
            search_results.append(
                {
                    "title": result.get("title") or "",
                    "href": href,
                    "body": result.get("snippet") or result.get("body") or "",
                }
            )

        return search_results or self._empty()
