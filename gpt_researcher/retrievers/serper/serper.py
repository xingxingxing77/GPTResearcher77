
import os
import requests
import json
import logging

import requests

from ...tools.adapters.search import ErrorSignalMixin, RetrieverNotConfigured

logger = logging.getLogger(__name__)


class SerperSearch(ErrorSignalMixin):
    def __init__(self, query, query_domains=None, country=None, language=None, time_range=None, exclude_sites=None):
        self.query = query
        self.query_domains = query_domains or None
        self.country = country or os.getenv("SERPER_REGION")
        self.language = language or os.getenv("SERPER_LANGUAGE")
        self.time_range = time_range or os.getenv("SERPER_TIME_RANGE")
        self.exclude_sites = exclude_sites or self._get_exclude_sites_from_env()
        self.api_key = self.get_api_key()
        self._reset_outcome()

    def _get_exclude_sites_from_env(self):
        exclude_sites_env = os.getenv("SERPER_EXCLUDE_SITES", "")
        if exclude_sites_env:
            return [site.strip() for site in exclude_sites_env.split(",") if site.strip()]
        return []

    def get_api_key(self):
        api_key = os.environ.get("SERPER_API_KEY")
        if not api_key:
            raise RetrieverNotConfigured("serper", "SERPER_API_KEY")
        return api_key

    def search(self, max_results=7):
        self._reset_outcome()
        print("正在用查询 {0} 搜索……".format(self.query))
        """适用于使用 Serper API 的通用互联网搜索查询。"""

        url = "https://google.serper.dev/search"

        headers = {
            'X-API-KEY': self.api_key,
            'Content-Type': 'application/json'
        }

        query_with_filters = self.query

        if self.exclude_sites:
            for site in self.exclude_sites:
                query_with_filters += f" -site:{site}"

        if self.query_domains:
            domain_query = " site:" + " OR site:".join(self.query_domains)
            query_with_filters += domain_query

        search_params = {
            "q": query_with_filters,
            "num": max_results
        }

        if self.country:
            search_params["gl"] = self.country

        if self.language:
            search_params["hl"] = self.language

        if self.time_range:
            search_params["tbs"] = self.time_range

        data = json.dumps(search_params)

        try:
            resp = requests.request("POST", url, timeout=10, headers=headers, data=data)
        except Exception as e:
            logger.warning(f"执行 Serper 搜索时出错：{e}")
            return self._fail(e)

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
