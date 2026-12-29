
import json
import logging
import os
import re
from typing import Literal, Optional, Sequence

import requests

from ...tools.adapters.search import ErrorSignalMixin, RetrieverNotConfigured

logger = logging.getLogger(__name__)

_SITE_OPERATOR_PATTERN = re.compile(r"site:(\S+)", re.IGNORECASE)


class TavilySearch(ErrorSignalMixin):

    def __init__(self, query, headers=None, topic="general", query_domains=None):
        self.query = query
        self.headers = headers or {}
        self.topic = topic
        self.base_url = "https://api.tavily.com/search"
        self.api_key = self.get_api_key()
        self.headers = {
            "Content-Type": "application/json",
        }
        self.query_domains = query_domains or None
        self._reset_outcome()

    def get_api_key(self):
        api_key = self.headers.get("tavily_api_key") or os.environ.get("TAVILY_API_KEY")
        if not api_key:
            raise RetrieverNotConfigured("tavily", "TAVILY_API_KEY")
        return api_key


    def _search(
        self,
        query: str,
        search_depth: Literal["basic", "advanced"] = "basic",
        topic: str = "general",
        days: int = 2,
        max_results: int = 10,
        include_domains: Sequence[str] = None,
        exclude_domains: Sequence[str] = None,
        include_answer: bool = False,
        include_raw_content: bool = False,
        include_images: bool = False,
        use_cache: bool = True,
    ) -> dict:

        data = {
            "query": query,
            "search_depth": search_depth,
            "topic": topic,
            "days": days,
            "include_answer": include_answer,
            "include_raw_content": include_raw_content,
            "max_results": max_results,
            "include_domains": include_domains,
            "exclude_domains": exclude_domains,
            "include_images": include_images,
            "api_key": self.api_key,
            "use_cache": use_cache,
        }

        response = requests.post(
            self.base_url, data=json.dumps(data), headers=self.headers, timeout=100
        )

        if response.status_code == 200:
            return response.json()
        else:
            response.raise_for_status()

    """
    执行一次 Tavily 搜索并返回下游统一格式 [{"href", "body"}]：
    会先把 LLM 生成的 site:domain 运算符转成 include_domains，并把 query 截断到 400 字符。
    返回项只有 href/body，不包含 raw_content——因此多数 Tavily 结果仍会进入抓取阶段。
    任何异常（含零结果）都会被吞掉并返回 []，不会向上抛。
    调用方是 get_search_results（默认检索器路径）。
    """
    def search(self, max_results=10):
        self._reset_outcome()
        try:
            query = self.query
            include_domains = self.query_domains
            site_domains = _SITE_OPERATOR_PATTERN.findall(query)
            if site_domains:
                query = _SITE_OPERATOR_PATTERN.sub("", query).strip()
                site_domains = [d.strip(",").split("/")[0] for d in site_domains]
                include_domains = list(dict.fromkeys(site_domains + (include_domains or [])))

            results = self._search(
                query[:400],
                search_depth="basic",
                max_results=max_results,
                topic=self.topic,
                include_domains=include_domains,
            )
            sources = results.get("results", [])
            if not sources:
                return self._empty()
            search_response = []
            for obj in sources:
                if not isinstance(obj, dict):
                    continue
                href = obj.get("url")
                if not href:
                    continue
                body = obj.get("content") or obj.get("snippet") or ""
                search_response.append({"href": href, "body": body})
        except Exception as e:
            logger.warning(f"错误：{e}。获取来源失败，将返回空结果。")
            return self._fail(e)
        return search_response or self._empty()
