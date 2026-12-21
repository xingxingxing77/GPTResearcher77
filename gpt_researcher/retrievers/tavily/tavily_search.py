"""GPT Researcher 的 Tavily API 搜索检索器。

本模块提供 TavilySearch 类，用于通过 Tavily API 执行网络搜索。
"""

import json
import logging
import os
import re
from typing import Literal, Optional, Sequence

import requests

from ...tools.adapters.search import ErrorSignalMixin, RetrieverNotConfigured

logger = logging.getLogger(__name__)

# Google 风格的 site:域名 运算符，Tavily API 不支持。
_SITE_OPERATOR_PATTERN = re.compile(r"site:(\S+)", re.IGNORECASE)


class TavilySearch(ErrorSignalMixin):
    """
    Tavily API 检索器
    """

    def __init__(self, query, headers=None, topic="general", query_domains=None):
        """
        初始化 TavilySearch 对象。

        Args:
            query (str): 搜索查询字符串。
            headers (dict, optional): 请求中附带的额外请求头，默认为 None。
            topic (str, optional): 搜索主题，默认为 "general"。
            query_domains (list, optional): 搜索限定的域名列表，默认为 None。
        """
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
        """
        获取 Tavily 的 API key
        Returns:

        """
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
        """
        内部搜索方法，负责向 API 发送请求。
        """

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
            # 若 HTTP 请求返回非成功状态码，这里会抛出 HTTPError
            response.raise_for_status()

    """
    执行一次 Tavily 搜索并返回下游统一格式 [{"href", "body"}]：
    会先把 LLM 生成的 site:domain 运算符转成 include_domains，并把 query 截断到 400 字符。
    返回项只有 href/body，不包含 raw_content——因此多数 Tavily 结果仍会进入抓取阶段。
    任何异常（含零结果）都会被吞掉并返回 []，不会向上抛。
    调用方是 get_search_results（默认检索器路径）。
    """
    def search(self, max_results=10):
        """
        执行 Tavily 搜索，规范化 site: 查询并返回 href/body 列表（异常时为空）。
        Returns:

        """
        self._reset_outcome()
        try:
            # LLM 生成的查询常用 Google 风格的 site: 运算符，
            # 而 Tavily 会拒绝这类查询（返回零结果）。这里将其
            # 转换为 Tavily 的 include_domains 参数。
            query = self.query
            include_domains = self.query_domains
            site_domains = _SITE_OPERATOR_PATTERN.findall(query)
            if site_domains:
                query = _SITE_OPERATOR_PATTERN.sub("", query).strip()
                # 只保留域名部分（Tavily 匹配域名而非路径）
                site_domains = [d.strip(",").split("/")[0] for d in site_domains]
                include_domains = list(dict.fromkeys(site_domains + (include_domains or [])))

            # 搜索查询（Tavily 会拒绝超过 400 字符的查询）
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
            # 返回结果。对每个来源都做缺失/None 字段的防护，
            # 避免单条格式异常的结果拖垮整页数据。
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
